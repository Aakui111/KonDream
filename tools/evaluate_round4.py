"""Compare the three saved adapters with the same held-out batches and noise draws."""
import json

import evaluate_round2 as paired


def main():
    paired.OUT = paired.ROOT / 'outputs/fubuki_round4'
    record = json.loads((paired.OUT / 'verification.json').read_text(encoding='utf-8'))
    candidate = record['lowest_single_validation']['step']
    paired.ADAPTERS = {
        500: paired.ROOT / record['source'],
        candidate: paired.OUT / f'checkpoint_{candidate:07d}',
        1000: paired.OUT / 'checkpoint_final',
    }
    paired.torch.set_num_threads(4)
    dist = paired.setup_distributed('cuda')
    if paired.torch.cuda.mem_get_info()[0] < 6100 * 1024**2:
        raise RuntimeError('GPU busy, defer validation')
    args = paired.parse_args(['--config', str(paired.DATA / 'train.yaml'),
                              '--manifest', str(paired.DATA / 'manifest.jsonl'),
                              '--max-steps', '1000', '--output-dir', str(paired.OUT),
                              '--no-wandb', '--no-progress'])
    cfg = paired.load_run_config(args, is_main_process=True).train_cfg
    paired.configure_tf32(cfg, dist.device, is_main_process=True)
    ckpt = paired.load_checkpoint(paired.BASE)
    mcfg = paired.read_v5_model_config(ckpt.model_config)
    tokenizer = paired.load_tokenizer(paired.BASE, mcfg)
    with paired.init_empty_weights(include_buffers=False):
        model = paired.TextToLatentRFDiT(mcfg, pretrained_backbone_config=ckpt.text_encoder_config,
                                         load_pretrained_backbone_weights=False)
    model.load_state_dict(ckpt.state, strict=True, assign=True)
    model.to(dist.device).eval()
    del ckpt
    paired.evaluate(model, tokenizer, cfg, dist)


if __name__ == '__main__':
    main()
