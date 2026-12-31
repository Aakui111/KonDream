"""Inference-only specialization for the desktop's fixed speaker and plain transcripts.

This class is never used for training or checkpoint export. Load the complete state
strictly first, then discard branches that the restricted request API cannot use.
"""
import json
import torch
from irodori_tts.conditions import Conditions
from irodori_tts.model import TextToLatentRFDiT


class FixedSpeechModel(TextToLatentRFDiT):
    def detach_checkpoint(self, path, *, text_only=False):
        """Read surviving tensors into independent allocations before LoRA merging.

        The safetensors loader above has already validated shapes/keys/dtypes.
        Reading into separate tensors avoids retaining or faulting in the whole
        file mapping when only a subset will survive INT8 packing on Windows.
        """
        # The text backbone isn't needed to bind the reference. Leave it mapped
        # until the other encoders have been released to limit the loading peak.
        target = self.pretrained_text_backbone if text_only else self
        prefix = "pretrained_text_backbone."
        state = {}
        with path.open("rb") as f, torch.no_grad():
            size = int.from_bytes(f.read(8), "little")
            header = json.loads(f.read(size))
            for name, param in target.state_dict(keep_vars=True).items():
                if not text_only and name.startswith(prefix):
                    state[name] = param
                    continue
                key = prefix + name if text_only else name
                start, end = header[key]["data_offsets"]
                if end-start != param.numel()*param.element_size() or not param.is_contiguous():
                    raise ValueError(f"Unexpected layout for {name}")
                fresh = torch.empty_like(param)
                f.seek(8+size+start)
                if f.readinto(fresh.reshape(-1).view(torch.uint8).numpy()) != end-start:
                    raise IOError(f"Short read for {name}")
                state[name] = fresh
        # Replace tensor objects, including views in persistent buffers: swapping
        # .data alone can keep the original storage alive through the view's base.
        target.load_state_dict(state, strict=True, assign=True)

    def drop_unused_encoders(self):
        # Emotion tags are part of text_ids. They never use the caption backbone.
        for name in ("pretrained_caption_backbone", "caption_encoder", "caption_norm",
                     "style_encoder", "style_norm", "prefix_encoder", "prefix_norm"):
            delattr(self, name)

    @torch.inference_mode()
    def bind_reference(self, ref, mask, tokenizer):
        """Project the reference *after* the speaker LoRA has been merged."""
        speaker, valid = self._encode_speaker({"ref_latent": ref, "ref_mask": mask}, ref)
        self.speaker = speaker
        self.valid = valid
        del self.speaker_encoder, self.speaker_norm
        self._encoded = None

        # Use the tokenizer's actual placeholder lengths. This keeps attention
        # shapes identical even for dropped branches and annotated dialogue.
        voice_len = tokenizer.encode("Voice: ").numel()
        style_len = tokenizer.encode("Style: ").numel()
        self.static_kv = {}
        for rows in (1, 3, 4):
            def empty(n, dim):
                return ref.new_zeros((rows, n, dim))

            def absent(n):
                return mask.new_zeros((rows, n))

            # Text is computed for the actual request below. All non-text K/Vs
            # are independent of the request and CFG only changes their masks.
            cond = Conditions(
                empty(1, self.cfg.text_dim), absent(1),
                speaker.expand(rows, -1, -1).contiguous(), valid.expand(rows, -1),
                empty(voice_len, self.cfg.caption_dim), absent(voice_len),
                empty(style_len, self.cfg.caption_dim), absent(style_len),
                *self.encode_prefix(empty(1, self.cfg.latent_dim), absent(1)),
            )
            self.static_kv[rows] = [
                block.attention.project_context(cond)[2:] for block in self.blocks
            ]
        for block in self.blocks:
            for source in ("speaker", "voice", "style", "latent"):
                for projection in ("wk_", "wv_"):
                    delattr(block.attention, projection + source)

    def encode_prefix(self, latent, mask):
        # Only the single dummy patch produced by pad_latents([]) is supported.
        if mask.shape[1] != 1:
            raise ValueError("Continuation is not supported by the desktop profile")
        rows = mask.shape[0]
        return (
            latent.new_zeros(rows, 1, self.cfg.prefix_dim), mask,
            mask.new_zeros((rows, 1), dtype=torch.long), mask.new_zeros(rows, dtype=torch.long),
        )

    def encode_conditions(self, batch, *, include_prefix=True):
        ids = batch["text_ids"]
        if include_prefix or len(ids) != 1:
            raise ValueError("Compact runtime requires one independent utterance")
        # Duration and RF generation encode identical tokens in this profile.
        if self._encoded is not None:
            old_ids, cond = self._encoded
            self._encoded = None
            if torch.equal(old_ids, ids) and torch.equal(cond.text_mask, batch["text_mask"]):
                return cond
        text = self.encode_text(ids, batch["text_mask"])
        vm, sm = batch["voice_mask"], batch["style_mask"]
        cond = Conditions(
            text, batch["text_mask"], self.speaker, self.valid,
            text.new_zeros(*vm.shape, self.cfg.caption_dim), vm,
            text.new_zeros(*sm.shape, self.cfg.caption_dim), sm,
            *self.encode_prefix(batch["prefix_latent"], batch["prefix_mask"]),
        )
        self._encoded = (ids, cond)
        return cond

    def project_context(self, conditions):
        rows = len(conditions.text)
        context = []
        for block, fixed in zip(self.blocks, self.static_kv[rows], strict=True):
            attn = block.attention
            shape = (attn.heads, attn.head_dim)
            k = attn.k_norm(attn.wk_text(conditions.text).unflatten(-1, shape))
            v = attn.wv_text(conditions.text).unflatten(-1, shape)
            context.append((k, v, *fixed))
        return context


def kept_samples(plan, latent, hop_length):
    """Same tail criterion, but only one device-to-host synchronization."""
    req = plan.req
    window = max(1, int(req.tail_window_size))
    if not req.trim_tail or not len(latent):
        return plan.target_samples
    padded = torch.nn.functional.pad(latent, (0, 0, 0, window - 1))
    windows = padded.unfold(0, window, 1).transpose(1, 2)
    flat = ((windows.std(dim=(1, 2), unbiased=False) < req.tail_std_threshold)
            & (windows.mean(dim=(1, 2)).abs() < req.tail_mean_threshold))
    # First match, or zero when none. Both zero and no match retain all samples.
    first = int(flat.int().argmax().item())
    return min(plan.target_samples, first * hop_length) if first else plan.target_samples
