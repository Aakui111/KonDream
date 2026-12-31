"""Offline optimizations for an inference-only CPU Voice."""
def optimize(voice, quantize=True):
    torch = voice.torch
    if voice.cuda or voice.dynamic:
        raise ValueError("Use merged CPU weights")
    runtime = voice.runtime
    for module in runtime.codec.model.modules():
        if hasattr(module, 'weight_g') and hasattr(module, 'weight_v'):
            torch.nn.utils.remove_weight_norm(module)
    if quantize:
        for block in runtime.model.blocks:
            for module, names in [(block.mlp, ('w1','w2','w3')),
                                  (block.attention, ('wq','wk','wv','wo','gate'))]:
                torch.ao.quantization.quantize_dynamic(
                    module, {name: torch.ao.quantization.default_dynamic_qconfig for name in names},
                    inplace=True, dtype=torch.qint8)
        assert not isinstance(runtime.model.blocks[0].mlp.w1, torch.nn.Linear)

def fast_decode(voice, mode="layout"):
    import types
    import torch
    from torch.nn import functional as F
    def snake(self,x):
        tmp = (self.alpha*x).sin_().square_()
        return tmp.mul_(self.recip).add_(x)

    def conv(self,x):
        x=self.pad(x)
        if self.kernel_size==(1,) and self.stride==(1,) and self.padding==(0,) and self.groups==1:
            return F.linear(x.transpose(1,2),self.weight[:,:,0],self.bias).transpose(1,2)
        return F.conv2d(x.unsqueeze(2),self.w2,self.bias,(1,self.stride[0]),
                        (0,self.padding[0]),(1,self.dilation[0]),self.groups).squeeze(2)

    def transpose(self,x):
        y=F.conv_transpose2d(x.unsqueeze(2),self.w2,self.bias,(1,self.stride[0]),
                            (0,self.padding[0]),(0,self.output_padding[0]),
                            self.groups,(1,self.dilation[0]))
        return self.unpad(y.squeeze(2))

    for layer in voice.runtime.codec.model.decoder.modules():
        kind=type(layer).__name__
        if kind=='Snake1d':
            layer.recip=(layer.alpha.detach()+1e-9).reciprocal()
            layer.forward=types.MethodType(snake,layer)
        if mode=='layout' and kind in ('NormConv1d','NormConvTranspose1d'):
            layer.w2=layer.weight.detach().unsqueeze(2).contiguous(memory_format=torch.channels_last)
            if getattr(voice, "compact", False):
                # The 3D view shares storage with the channels-last 4D kernels.
                layer.weight.data = layer.w2.squeeze(2)
            layer.forward=types.MethodType(conv if kind=='NormConv1d' else transpose,layer)

def cache_time(model):
    """RF only. Cache the AdaLN terms that depend only on time, never on text."""
    import torch
    from functools import lru_cache
    from torch.nn.functional import silu
    original = model._timestep_condition

    @lru_cache(maxsize=48)
    def embed(times, dtype):
        return original(torch.tensor(times, dtype=dtype), None, dtype)

    def timestep(t, delta_t, dtype):
        if delta_t is not None:
            raise ValueError("Only RF models can reuse CPU timestep projections")
        return embed(tuple(t.tolist()), dtype)

    def install(module):
        @lru_cache(maxsize=48)
        def terms(cond):
            a,b,c = cond.chunk(3,dim=-1)
            shift = module.shift_up(module.shift_down(silu(a))) + a
            scale = module.scale_up(module.scale_down(silu(b))) + b
            gate = module.gate_up(module.gate_down(silu(c))) + c
            return shift, 1.0 + scale, gate.tanh()

        def forward(x, cond_embed):
            shift, scale, gate = terms(cond_embed)
            y = x * torch.rsqrt((x*x).mean(dim=-1,keepdim=True)+module.eps)
            return y*scale+shift, gate
        module.forward = forward

    model._timestep_condition = timestep
    for block in model.blocks:
        install(block.attention_adaln)
        install(block.mlp_adaln)

def enable_fast_cpu(voice):
    optimize(voice)
    fast_decode(voice)
    cache_time(voice.runtime.model)
    if voice.compact:
        import gc
        gc.collect()
    voice.info["cpu_mode"] = "int8"
