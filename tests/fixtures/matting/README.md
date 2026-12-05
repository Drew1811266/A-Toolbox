# A mug with a known alpha matte

The original blue ceramic mug, its handle, materials, camera and lights are defined in `render_mug.py`. Blender renders the object on a transparent film. `make.py` composites that render over a seeded wood-grain background and saves the original antialiased alpha separately. The two checked-in files are the 640 × 512 test input `mug.jpg` and its lossless reference `mug-alpha.png`. They and the scripts are licensed under Apache-2.0. [Renderer](render_mug.py) · [Compositor](make.py) · [Project license](../../../LICENSE)

From the repository root, with Blender 5.3 and Pillow 13 installed, run

```sh
blender --background --factory-startup -t 8 --python-exit-code 1 --python tests/fixtures/matting/render_mug.py -- .work/matting/mug.png
python tests/fixtures/matting/make.py .work/matting/mug.png tests/fixtures/matting/mug --textured
```

At source coordinates (250, 210) the mug body is opaque. The handle opening at (472, 231) and the background at (8, 8) are transparent in the reference. The integration test also compares the full matte, counts partially transparent pixels and resizes the returned export. [Cutout tests](../../test_matting.py)

The larger model comparison adds separately obtained portraits and controller photographs. Its data sources, terms and preparation steps are in the [model evaluation](../../../docs/evaluation/matting.md).
