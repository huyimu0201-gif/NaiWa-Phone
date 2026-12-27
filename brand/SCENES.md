# Phase 3B 插画

四张本地参考先由 `tools/crop_naiwa_refs.py` 逐行定位视频画面上下边界，去掉手机界面、压缩边缘和三视图下方的说明。每张裁片经目视检查后才送入内置 ImageGen。接口没有返回可核实的模型版本。裁片和生成母图仅留在忽略发布的 `dist/phase3b/` 目录。

## 交付资源

- [四个场景](../desktop/scenes/)来自同一张 1536 × 1024 母图，按四等分拆开，每格内缩 4 像素，导出 760 × 504 的 WebP。
- 欢迎横幅分别导出 1080 × 360 的 [guide-welcome.webp](../desktop/scenes/guide-welcome.webp) 和 480 × 160 的 [studio.webp](../desktop/scenes/studio.webp)。前者仅教程加载，后者给工作台入口使用。
- 六张图均单独编码为 WebP，质量 89。桌面构建按文件名复制，发布检查逐个核对 SHA-256。原有 PC 和 Android 图标保持独立。

## 四场景提示词

```text
Use case: illustration-story. Create ONE unified illustration atlas for NaiWa Phone, landscape 3:2 image. Exactly four equal rectangular cells in a precise 2 by 2 grid, split at x=50% and y=50%, NO margins, NO gutters, NO separators or labels. Each cell is an independent, very clean and airy cinematic miniature still life. Images 1,2,3,4 supplied are character identity references only, four angles of the SAME yellow mascot. Match it faithfully in all four scenes: soft pear shaped smooth yellow body continuous into little domed head, round warm cream belly, slightly protruding green eyes with large black pupils, a tiny calm straight line mouth, brown dipped three-finger hands and three-toed feet. No ears, nose, clothes or hair. ONE mascot per cell.
Art direction: high-end tactile 3D editorial illustration, fine matte soft touch surfaces, gentle warm diffused morning light with subtle directional shadows and tiny highlights, minimalist modern desktop objects in porcelain white and aluminum. Cozy and quiet, muted pastel backgrounds. No UI, no logos, no typography, no watermark or letters anywhere. In every cell frame the mascot fully with air above the head. Keep the mascot and props as one substantial compact composition slightly right of center (60% across each cell) with breathing room, soft backdrop and negative space on the left. Consistent scale, lighting, proportions and visual language across cells.
Top left: seated cross-legged on a pale sage cushion, holding a small silver smartphone upright in both hands looking at it, one neatly curled white USB cable on the floor. Serene very pale mint studio alcove and faint window shadows.
Top right: leaning on a warm white desk next to a little open silver laptop, mascot gently pointing at an upright phone on a tiny white stand in front of it. Misty powder blue studio wall, soft daylight.
Bottom left: lying contentedly on its belly on a pillowy white cloud in a very light lilac sky, holding a mobile phone to its ear, two tiny distant clouds only.
Bottom right: at a pale birch work surface with a small designer porcelain espresso cup and an ivory mechanical keyboard, gently pressing one large key with a fingertip, three-quarter view. Warm linen studio wall with quiet sunlit geometric shadows. 
Four coherent, edge-to-edge artwork panels, no borders. Be extremely faithful to the input character.
```

## 欢迎横幅提示词

第五张风格参考使用上一步生成的四场景整图。

```text
Use case: illustration-story. Design a single cinematic panoramic editorial banner for a premium, understated desktop mirroring application. Landscape, very wide 3:1 composition. First four images are references to the SAME mascot NaiWa, the last image is a style and color reference only. Exactly ONE mascot on the far RIGHT THIRD, occupying only the rightmost 30% of the frame. One scene, no panels, no grid. Preserve the mascot's gentle quirky identity: a pear-shaped smooth yellow body and head seamlessly connected, big pale cream belly, tiny line smile, round green slightly protruding eyes with dark pupils, brown dipped three-finger hands. No ears, nose, hair or clothes.
On the far right of a pale sunlit maple breakfast counter NaiWa leans slightly over the counter, holding a small graphite smartphone in the left hand and giving a friendly little hello wave with the other, gaze towards the viewer. Charming study of a tactile designer figurine. Show head, shoulders, hands, phone and round belly above counter, keep all of the head inside with generous margin. Immediately next to it a tiny off-white espresso mug. A soft out of focus olive leaf detail touches only the far upper right corner. The LEFT 60% is pure uninterrupted soft ivory warm plaster wall and matching counter, gentle large diagonal shadows of a distant window. Spacious and quiet. Style exactly like the provided scene reference: high-end matte 3D illustration, exquisite softness and material, warm directional morning sunlight, gentle soft-edged shadows, clean art direction. Cream and light oak palette. No letters, words, panels, borders, UI, logos, watermarks or graphic elements.
```
