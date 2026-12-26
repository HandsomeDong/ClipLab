# Video Subtitle Remover (VSR)

ClipLab uses the STTN auto subtitle removal checkpoint distributed by
[YaoFANGUK and VSR contributors](https://github.com/YaoFANGUK/video-subtitle-remover/tree/66241f64c1be5ea6673bb33d10862324258e97ad).
The upstream project is distributed under Apache License 2.0. The full
license is included in [VSR-LICENSE.md](VSR-LICENSE.md).

The original checkpoint is
[backend/models/sttn-auto/infer_model.pth](https://github.com/YaoFANGUK/video-subtitle-remover/blob/66241f64c1be5ea6673bb33d10862324258e97ad/backend/models/sttn-auto/infer_model.pth).
Its SHA-256 is `c8408c9dd1300bd7000ea3a81b8236db89d9c0f185837781e38283c1e464675b`.

ClipLab converts the pinned parameters to a six-frame FP16 ONNX inference graph
with integrated input normalization and RGB output. The network layout follows
[auto_sttn.py](https://github.com/YaoFANGUK/video-subtitle-remover/blob/66241f64c1be5ea6673bb33d10862324258e97ad/backend/inpaint/sttn/auto_sttn.py).
ClipLab implements its own shot boundaries, subtitle masks, compositing and
video I/O. No training data or user videos are included in the model.
