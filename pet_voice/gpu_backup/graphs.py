"""Bounded RF velocity graphs for one fixed, merged voice on CUDA."""

from dataclasses import fields
from functools import partial

import torch


def _time_condition(module, frequencies, t, delta_t, dtype):
    # Match Irodori's sinusoid exactly, without a host scalar copy during capture.
    if delta_t is not None:
        raise ValueError("Only RF is supported")
    angles = t[:, None].float() * frequencies[None, :]
    emb = torch.cat((angles.cos(), angles.sin()), dim=-1).to(t.dtype)
    return module(emb.to(dtype))[:, None, :]


class _ScheduledNorm(torch.nn.Module):
    """Same RMS normalization with the step's fixed modulation values."""

    def __init__(self, index, eps):
        super().__init__()
        self.index, self.eps = index, eps

    def forward(self, x, table):
        shift, scale, gate = table[self.index].unbind(0)
        y = x.float()
        y = y * torch.rsqrt((y * y).mean(dim=-1, keepdim=True) + self.eps)
        return (y * scale + shift).to(x.dtype), gate


@torch.inference_mode()
def bind_schedule(model, steps):
    """Only for the fixed BF16 single-utterance RF profile with linear time."""
    from irodori_tts.rf import _time_schedule
    from torch.nn.functional import silu

    times = torch.cat([_time_schedule(n, "linear", -1.0, model.device)[:-1]
                       for n in steps]).to(torch.bfloat16).unique()
    # The positive BF16 bit pattern gives a collision-free device lookup.
    indices = torch.full((16384,), -1, dtype=torch.long, device=model.device)
    indices[times.view(torch.int16).long()] = torch.arange(len(times), device=model.device)
    modules = [(block, attr) for block in model.blocks
               for attr in ("attention_adaln", "mlp_adaln")]
    tables = {}
    for rows in (1, 3, 4):
        entries = []
        for time in times.unbind():
            cond = model._timestep_condition(time.expand(rows).contiguous(), None, times.dtype)
            a, b, c = cond.chunk(3, dim=-1)
            sa, sb, sc = silu(a), silu(b), silu(c)
            terms = []
            for block, attr in modules:
                layer = getattr(block, attr)
                shift = layer.shift_up(layer.shift_down(sa)) + a
                scale = layer.scale_up(layer.scale_down(sb)) + b
                gate = layer.gate_up(layer.gate_down(sc)) + c
                terms.extend((shift[0], 1.0 + scale[0], gate[0].tanh()))
            entries.append(torch.stack(terms).reshape(len(modules), 3, 1, 1, -1))
        table = torch.stack(entries)
        tables[rows] = next((v for v in tables.values() if torch.equal(v, table)), table)

    def lookup(t, delta_t, dtype):
        index = indices.index_select(0, t[:1].view(torch.int16).long())
        return tables[t.shape[0]].index_select(0, index)[0]

    model._timestep_condition = lookup
    del model.cond_module
    for i, (block, attr) in enumerate(modules):
        setattr(block, attr, _ScheduledNorm(i, getattr(block, attr).eps))


def _buffer(tensor, width=None):
    shape = list(tensor.shape)
    if width is not None:
        shape[1] = width
    return tensor.new_zeros(shape)


def _refresh(dst, src):
    if dst.shape == src.shape:
        dst.copy_(src)
    else:
        dst[:, :src.shape[1]].copy_(src)
        dst[:, src.shape[1]:].zero_()


class _Slot:
    def __init__(self, velocity, inputs, stream, frames, tokens, fixed=False):
        x, t, cond, mask, kv = inputs
        self.x = _buffer(x, frames)
        self.t = _buffer(t)
        self.mask = _buffer(mask, frames)
        self.cond = type(cond)(**{
            f.name: _buffer(getattr(cond, f.name), tokens if f.name in ("text", "text_mask") else None)
            for f in fields(cond)
        })
        # In Irodori v5 only the first two projections are for the text.
        # The compact model owns immutable speaker and masked K/V projections.
        # Capture their addresses directly instead of copying them per sentence.
        self.copy_width = 2 if fixed else len(kv[0])
        self.kv = [
            tuple(_buffer(v, tokens if i < 2 else None) if i < self.copy_width else v
                  for i, v in enumerate(layer)) for layer in kv
        ]
        self.last = None
        self.fill(*inputs)
        args = (self.x, self.t, self.cond, self.mask)
        self.graph = torch.cuda.CUDAGraph()
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            for _ in range(3):
                velocity(*args, context_kv=self.kv)
        torch.cuda.current_stream().wait_stream(stream)
        with torch.cuda.graph(self.graph, stream=stream):
            self.result = velocity(*args, context_kv=self.kv)

    def fill(self, x, t, cond, mask, kv):
        _refresh(self.x, x)
        self.t.copy_(t)
        if self.last is kv:
            return
        self.last = kv
        _refresh(self.mask, mask)
        for f in fields(cond):
            _refresh(getattr(self.cond, f.name), getattr(cond, f.name))
        for dst, src in zip(self.kv, kv, strict=True):
            for cached, fresh in zip(dst[:self.copy_width], src[:self.copy_width], strict=True):
                _refresh(cached, fresh)


class ShortGraphs:
    """Capture at warmup only. Longer texts and other batch shapes stay eager."""

    def __init__(self, model):
        if model.cfg.flow_parameterization == "meanflow":
            raise ValueError("Graphs require the v5 RF model")
        half = model.cfg.timestep_embed_dim // 2
        freq = 1000.0 * torch.exp(
            -torch.log(torch.tensor(10000.0, device=model.device, dtype=torch.float32))
            * torch.arange(half, device=model.device, dtype=torch.float32) / half
        )
        model._timestep_condition = partial(_time_condition, model.cond_module, freq)
        self.original = model.velocity
        self.fixed = hasattr(model, "static_kv")
        self.stream = torch.cuda.Stream()
        self.slots = {}
        self.warming = True
        self.replays = 0
        model.velocity = self

    def __call__(self, x, t, cond, mask, *, context_kv):
        rows, width = x.shape[:2]
        frames, tokens = 96, 32
        if width > frames or cond.text.shape[1] > tokens or rows not in (1, 3, 4):
            return self.original(x, t, cond, mask, context_kv=context_kv)
        key = (rows, cond.speaker.shape, cond.voice.shape, cond.style.shape, cond.prefix.shape)
        slot = self.slots.get(key)
        inputs = x, t, cond, mask, context_kv
        if slot is None:
            if not self.warming or len(self.slots) >= 3:
                return self.original(x, t, cond, mask, context_kv=context_kv)
            slot = _Slot(self.original, inputs, self.stream, frames, tokens, self.fixed)
            self.slots[key] = slot
        else:
            slot.fill(*inputs)
        slot.graph.replay()
        self.replays += 1
        return slot.result[:, :width].clone()

    def release_inputs(self):
        for slot in self.slots.values():
            slot.last = None
