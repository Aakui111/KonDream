"""Character-aware PyTorch CPU/CUDA desktop engine, isolated from the Rust runtime."""

import os
import sys
import time
from threading import Event

from ..engine_types import (
    Clip, DEFAULT_STEPS, ROOT, STEPS, Interrupted, encode_wave,
)

from ..characters import DEFAULT_CHARACTER, get_character, validate_character_id
from ..gpu_fallback import runtime_root


def voice_assets(character):
    spec = get_character(validate_character_id(character))
    compact = spec.voice_model.with_name("compact.safetensors")
    checkpoint = compact if compact.is_file() else spec.voice_model
    for path in (checkpoint, spec.voice_latent):
        if not path.is_file():
            raise FileNotFoundError(path)
    return spec, checkpoint


class Voice:
    def __init__(self, *, character=DEFAULT_CHARACTER, precision="bf16", graphs=False,
                 backend="cuda", threads=4, compact=False):
        start = time.perf_counter()
        spec, checkpoint = voice_assets(character)
        self.character = character
        self.greeting = spec.warmup_greeting
        reference = self.reference = str(spec.voice_latent)
        codec_path = ROOT / "models/DACVAE/weights.pth"
        if not codec_path.is_file():
            raise FileNotFoundError(codec_path)
        runtime = runtime_root()
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        # Use a separate wheel directory for CPU only; never mix torchaudio builds.
        cpu_packages = runtime / ".petcpu"
        if backend == "cpu" and "torch" not in sys.modules and all(
            (cpu_packages / package / "__init__.py").is_file() for package in ("torch", "torchaudio")
        ):
            sys.path.insert(0, str(cpu_packages))
        sys.path.insert(0, str(runtime / "Irodori-TTS"))
        import torch
        from irodori_tts.inference_runtime import InferenceRuntime, RuntimeKey, SamplingRequest

        if backend not in ("cpu", "cuda") or (
            backend == "cpu" and (graphs or precision != "fp32")
        ):
            raise ValueError("CPU requires FP32; CUDA graphs require CUDA")
        self.compact = compact
        self.backend = backend
        self.cuda = backend == "cuda"
        self.accelerator = getattr(torch, backend) if backend != "cpu" else None
        if self.cuda and not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable. Use the Irodori-TTS CUDA environment.")
        if precision == "bf16":
            supports_bf16 = (
                torch.cuda.is_bf16_supported() if self.cuda else
                False
            )
            if not supports_bf16:
                raise RuntimeError(f"{backend.upper()} does not support BF16")
        torch.set_num_threads(threads)
        self.torch = torch
        self.request = SamplingRequest
        self.dynamic = False
        self.precision = precision

        class FixedRuntime(InferenceRuntime):
            # This service never switches speaker or reference length. Cache the validated
            # reference tensors, including the mask, for the two benchmark batch sizes.
            def _kept_samples(self, plan, latent):
                if compact:
                    from .fixed_model import kept_samples
                    return kept_samples(plan, latent, self._hop_length)
                return super()._kept_samples(plan, latent)

            def _load_reference_latent(self, *, req, batch_size, messages, uses_speaker):
                if req.ref_latent != reference or req.max_ref_seconds is not None:
                    raise ValueError("Unexpected reference for the single-speaker runtime")
                if batch_size not in self.references:
                    self.references[batch_size] = super()._load_reference_latent(
                        req=req, batch_size=batch_size, messages=messages, uses_speaker=uses_speaker
                    )
                return self.references[batch_size]

        imported = time.perf_counter()
        key = RuntimeKey(
            checkpoint=str(checkpoint),
            codec_repo=str(codec_path),
            model_device=backend,
            model_precision=precision,
            codec_device=backend,
            codec_precision="fp32",
        )
        from accelerate import init_empty_weights
        from irodori_tts.checkpoint import load_checkpoint, load_tokenizer, read_v5_model_config
        from irodori_tts.codec import DACVAECodec
        from irodori_tts.devices import move_module, resolve_runtime_dtype
        from irodori_tts.model import TextToLatentRFDiT

        # Skip random initialization of the 4.75 GB model. Non-persistent rotary
        # buffers must still be built on CPU. Strict assignment checks all weights.
        saved = load_checkpoint(key.checkpoint)
        config = read_v5_model_config(saved.model_config)
        model_class = TextToLatentRFDiT
        if compact:
            from .fixed_model import FixedSpeechModel
            model_class = FixedSpeechModel
        with init_empty_weights(include_buffers=False):
            model = model_class(
                config, pretrained_backbone_config=saved.text_encoder_config,
                load_pretrained_backbone_weights=False,
            )
        model.load_state_dict(saved.state, strict=True, assign=True)
        train_cfg = saved.train_config
        del saved
        if compact:
            model.drop_unused_encoders()
            if not self.accelerator:
                model.detach_checkpoint(checkpoint)
        device = torch.device(key.model_device)
        dtype = resolve_runtime_dtype(precision=precision, device=device)
        if compact and self.accelerator:
            # Move one tensor at a time instead of retaining a full host BF16
            # staging copy. Keep complex rotary factors and integer masks intact.
            model._apply(lambda t: t.to(device=device,
                                        dtype=dtype if t.is_floating_point() else t.dtype))
            model.eval()
        else:
            with torch.no_grad():
                for p in model.parameters():
                    if p.is_floating_point() and p.dtype != dtype:
                        p.data = p.data.to(dtype=dtype)
            move_module(model, device=device, dtype=dtype).eval()
        tokenizer = load_tokenizer(key.checkpoint, config)
        base_ready = time.perf_counter()
        codec = DACVAECodec.load(repo_id=key.codec_repo, device=backend, dtype=torch.float32)
        if compact:
            # Reference is already a latent, so the waveform encoder is never used again.
            del codec.model.encoder
            if self.accelerator:
                for child in codec.model.decoder.modules():
                    if hasattr(child, "weight_g") and hasattr(child, "weight_v"):
                        torch.nn.utils.remove_weight_norm(child)
        if codec.latent_dim != config.latent_dim:
            raise RuntimeError("DACVAE and Irodori latent dimensions differ")
        self.runtime = FixedRuntime(
            key=key, model_cfg=config, train_cfg=train_cfg, model=model, tokenizer=tokenizer,
            codec=codec,
        )
        self.runtime.references = {}
        if self.accelerator:
            self.accelerator.synchronize()
        loaded = time.perf_counter()
        if compact:
            with torch.inference_mode():
                ref, mask = self.runtime._load_reference_latent(
                    req=SamplingRequest(text=self.greeting, ref_latent=reference),
                    batch_size=1, messages=[], uses_speaker=True,
                )
                self.runtime.model.bind_reference(ref, mask, tokenizer)
        if self.accelerator:
            self.accelerator.synchronize()
            self.accelerator.empty_cache()
        self.graphs = None
        self.wait_event = torch.cuda.Event(blocking=True) if self.cuda and compact else None
        if graphs:
            if precision != "bf16":
                raise ValueError("Graphs require the merged BF16 voice")
            from .graphs import ShortGraphs
            self.graphs = ShortGraphs(self.runtime.model)
            if compact:
                from .graphs import bind_schedule
                bind_schedule(self.runtime.model, STEPS)
        self.info = dict(
            gpu=self.accelerator.get_device_name() if self.accelerator else None,
            model_device=str(next(self.runtime.model.parameters()).device),
            codec_device=str(next(codec.model.decoder.parameters()).device),
            backend=backend,
            compact=compact,
            torch=str(torch.__version__),
            precision=precision,
            merged=True,
            character=character,
            engine_revision=f"merged-reference-v2-{backend}-{precision}-{int(compact)}-{spec.voice_latent.stat().st_mtime_ns}",
            adapter=spec.voice_adapter,
            reference=str(spec.voice_latent.relative_to(ROOT)),
            watermarked=self.runtime.watermarker.ready,
            import_s=round(imported - start, 3),
            base_s=round(base_ready - imported, 3),
            codec_and_watermark_s=round(loaded - base_ready, 3),
            load_s=round(loaded - imported, 3),
            merge_s=round(time.perf_counter() - loaded, 3),
        )

    def trim(self):
        """Called on the worker only when no synthesis is running."""
        if self.accelerator and self.compact:
            self.accelerator.empty_cache()

    def warmup(self, steps=DEFAULT_STEPS):
        start = time.perf_counter()
        self.synthesize(self.greeting, steps=steps, seed=3000)
        if self.graphs:
            self.synthesize("[gentle, reassuring]大丈夫だよ。", steps=steps, seed=3000)
            self.graphs.warming = False
            self.info["graph_slots"] = len(self.graphs.slots)
        self.info["warmup_s"] = round(time.perf_counter() - start, 3)
        if self.accelerator:
            self.info["resident_mib"] = round(self.accelerator.memory_allocated() / 2**20)

    def synthesize(self, text, steps=DEFAULT_STEPS, seed=None, cancel: Event | None = None,
                   candidates=1, progress=None):
        def check(done, total):
            if done and self.wait_event is not None:
                self.wait_event.record()
                self.wait_event.synchronize()
            cancelled = cancel is not None and cancel.is_set()
            if cancelled:
                raise Interrupted()
            if progress is not None:
                progress(done, total)

        if self.compact and self.graphs and steps not in STEPS:
            raise ValueError("Unsupported sampling schedule")
        if self.compact and candidates != 1:
            raise ValueError("The compact runtime supports exactly one candidate")
        check(0, steps)
        start = time.perf_counter()
        req = self.request(
            text=text,
            ref_latent=self.reference,
            num_steps=steps,
            num_candidates=candidates,
            seed=seed,
        )
        try:
            result = self.runtime.synthesize(req, step_callback=check)
        finally:
            if self.compact:
                self.runtime.model._encoded = None
            if self.graphs:
                self.graphs.release_inputs()
        if cancel is not None and cancel.is_set():
            raise Interrupted()
        stages = {k: round(v * 1000, 2) for k, v in result.stage_timings}
        audios = []
        for i, audio in enumerate(result.audios):
            samples = audio.detach().float().reshape(-1).numpy()
            wav, peak = encode_wave(samples, result.sample_rate)
            audios.append(Clip(
                wav, len(samples) / result.sample_rate, result.sample_rate,
                result.used_seed + 100000 * i, round(1000 * (time.perf_counter() - start), 2),
                stages, round(peak, 5),
            ))
        return audios
