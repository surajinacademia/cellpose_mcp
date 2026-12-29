# Third-party notices

The code in this repository is covered by [LICENSE](LICENSE) (BSD-3-Clause). The images, runtime dependencies, and model weights listed below keep their owners' terms.

## Cellpose example images

`demo_images/img00.png` to `demo_images/img22.png`, and `poster/poster_images/img00.png`, are the example images published on the [Cellpose website](https://www.cellpose.org) (`https://www.cellpose.org/static/images/`). The segmentation figures made from them (`demo_images/img00_masks.png`, `demo_images/segmentation_comparison.png`, and `poster/poster_images/img00_annotated_overlay.png`) contain the same images.

These images are subject to the [HHMI Research Content Terms and Conditions](https://www.cellpose.org/dataset): limited non-commercial, educational, research, and personal use only. They are not licensed under BSD-3-Clause. Cellpose is described in Stringer, C., Wang, T., Michaelos, M., and Pachitariu, M., "Cellpose: a generalist algorithm for cellular segmentation", *Nature Methods* 18, 100–106 (2021).

## Cellpose 4 and required dependencies

- **Cellpose code:** The server calls [Cellpose](https://github.com/MouseLand/cellpose) (`cellpose>=4.3,<5`) at run time and declares it as a Python dependency. The Cellpose source code is licensed under the BSD-3-Clause License (Copyright 2020 Howard Hughes Medical Institute).
- **Segment Anything (`segment_anything`):** Cellpose 4 installs [Segment Anything](https://github.com/facebookresearch/segment-anything) as a dependency for its `cpsam` and `cpsam_v2` backbones. `segment_anything` is licensed under the Apache License 2.0.
- **Built-in Cellpose model weights (`cpsam_v2`, `cpsam`, `cpdino`, `cpdino-vitb`):** Pretrained weights are not bundled with `cellpose-mcp`; Cellpose downloads them at run time from [Hugging Face](https://huggingface.co/mouseland/cellpose-sam). Per the Cellpose README, all Cellpose built-in models are trained on data licensed under **CC-BY-NC** (non-commercial), and the Cellpose annotated dataset is CC-BY-NC. Check the Cellpose documentation before commercial use.

## Optional DINOv3 package (`cpdino` and `cpdino-vitb`)

`cellpose-mcp` does **not** bundle, redistribute, or depend on [DINOv3](https://github.com/facebookresearch/dinov3). The `cpdino` and `cpdino-vitb` models are only enabled at run time if you separately install `dinov3` yourself.

`dinov3` is governed by Meta's custom [DINOv3 License](https://github.com/facebookresearch/dinov3/blob/main/LICENSE.md), which is not an OSI open-source license and includes its own acceptance, redistribution, publication-acknowledgment, trade-control, patent-termination, and indemnification terms. Review and accept Meta's license before installing `dinov3`.

## Walkthrough poster

The logo and images in `walkthrough/poster.pdf` and `walkthrough/poster.png` keep their own terms; [walkthrough/SOURCES.md](walkthrough/SOURCES.md) lists each source and license.
