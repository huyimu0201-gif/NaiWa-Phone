# NaiWa Phone 0.5.0 · Prism 视觉资产

[桌面构建](../desktop/build.mjs)将下列 10 张 WebP 从 `desktop/scenes/` 原样复制到 `desktop/dist/`。前端用 `./文件名.webp` 引用。桌面共 169,600 字节，[Android 徽标](../companion/res/drawable-nodpi/naiwa_badge.webp)另占 8,940 字节，与桌面徽标内容相同。Companion 的最低 API 为 29，可直接使用透明 WebP。

| 文件 | 像素 | 字节 | 通道 | 四周最小全透明宽度 | 用途或现有角色 |
| --- | ---: | ---: | --- | ---: | --- |
| [stage-aurora-dark.webp](../desktop/scenes/stage-aurora-dark.webp) | 1600 × 900 | 49,568 | RGB | — | obsidian、clay |
| [stage-aurora-light.webp](../desktop/scenes/stage-aurora-light.webp) | 1600 × 900 | 35,756 | RGB | — | crystal、parchment |
| [naiwa-hero-idle.webp](../desktop/scenes/naiwa-hero-idle.webp) | 512 × 512 | 19,386 | RGBA | 24 px | 工作台空闲态 |
| [naiwa-badge.webp](../desktop/scenes/naiwa-badge.webp) | 256 × 256 | 8,940 | RGBA | 10 px | 桌面与 Companion 共用 |
| [pet-codex.webp](../desktop/scenes/pet-codex.webp) | 192 × 192 | 10,256 | RGBA | 6 px | codex · 龙 |
| [pet-claude.webp](../desktop/scenes/pet-claude.webp) | 192 × 192 | 10,814 | RGBA | 6 px | claude · 螃蟹 |
| [pet-dsh.webp](../desktop/scenes/pet-dsh.webp) | 192 × 192 | 9,980 | RGBA | 6 px | dsh · 鲸 |
| [pet-agy.webp](../desktop/scenes/pet-agy.webp) | 192 × 192 | 9,092 | RGBA | 6 px | agy · 猫 |
| [pet-gemini.webp](../desktop/scenes/pet-gemini.webp) | 192 × 192 | 9,204 | RGBA | 6 px | cursor · 狐 |
| [pet-agent.webp](../desktop/scenes/pet-agent.webp) | 192 × 192 | 6,604 | RGBA | 6 px | muse · 兔 |

角色列对应 [Pets.tsx](../desktop/src/Pets.tsx) 的六个常驻槽位。按交付命名保留 `pet-gemini.webp` 和 `pet-agent.webp`，造型分别对应现有的狐和兔。文件名不参与客户端识别，现有通用 `agent` 仍是访客。这里提供下一轮界面使用的资源，保留当前界面与交互。

## 导出与验收

使用内置 ImageGen 分别生成十张母图。接口没有提供模型版本选择或可核验的版本号。输入图只用本项目的品牌图和宠物图。NaiWa Coach 仅供目视参考。素材按项目的 Apache-2.0 许可管理。

两张背景缩放并居中裁到 1600 × 900，WebP 质量 99。角色使用生成图的透明通道，去除低透明度杂点后，等比例缩放主体并补透明边。主形象、徽标和宠物的主体最长边分别为 464、236 和 180 px，WebP 质量分别为 93、94 和 85，透明通道无损。已逐张在深青和浅色底上检查轮廓。

`python -B -X utf8 -m pytest -q tests/test_prism_assets.py` 检查尺寸、通道、透明留白、字节数和两端徽标。背景每张上限 65,000 字节，每只宠物小于 12,000 字节。[发布审计](../tools/audit_release.py)固定每张图的 SHA-256，并对比构建目录中的文件。

## 生成提示词

每张图使用该组的共用段落，接一个空格和对应文件的段落。角色均指定透明背景，背景图均指定不透明。

### 背景

无图片输入。

```text
Use case: stylized-concept. Asset: NaiWa Phone Prism workbench, original ambient wallpaper, ultra-wide landscape 16:9, full bleed. Make a refined restrained abstract photograph of optical light through defocused frosted glass. The whole image is soft luminous continuous atmospheric COLOR, a couple of beautifully balanced overlapping enormous diffused pools of colored light and just a hint of a curved lens caustic near the perimeter, dissolving into mist. Center 55 percent especially calm, low contrast and generous negative space for UI. Absolutely smooth tones, subtle tonal richness, designer art direction. No horizon or landscape, no objects, no recognizable shapes, no people, no hard lines, no stars or specks, no bokeh dots, no fabric, no rendered device or interface, no text or symbols, no watermark, no borders.
```

`stage-aurora-dark.webp`

```text
DARK edition. Deep obsidian blue-black ink (#07171c) in the quiet center and most of canvas, dark translucent teal curves, a soft glowing deep emerald aurora pool at the upper left bleeding gently into center, a very subtle warm honey amber rim light at the far lower right, dark peacock undertones near bottom. Rich dark shadows, overall DARK and meditative, well exposed emerald yet nothing bright white.
```

`stage-aurora-light.webp`

```text
LIGHT edition. Airy pearl white (#f3f7f7) in the quiet center and most of canvas, ice blue translucent curves, a soft luminous clear glacial blue pool at the upper left bleeding gently into center, a whisper of pale sage green glow at the far lower right, pearlescent ivory undertones near bottom. Clear delicate pastel tones, sufficient shades of beautiful ice-blue and sage to show the light, high-key, meditative, nothing dark.
```

### 奶蛙

两张均以 [phone_logo.png](phone_logo.png) 为角色参考。

```text
Use case: identity-preserve. Style and pose variant of this supplied NaiWa frog mascot for an original desktop and phone UI asset. Preserve the identity of the yellow mascot in the reference exactly: very smooth rounded dome of a head blending seamlessly into a pear-shaped sunny butter-yellow body without a neck, wide-set round glossy black eyes with thick pistachio-green irises nestled INSIDE the face, a tiny gently upturned dark smile, warm vanilla cream belly. No nose, no eye stalks, no external ears, no hair or clothing. Softly polished designer vinyl with satiny clay softness and subtle mint glass reflections in the eyes. Warm yellow mids and honey gold occlusion, diffuse warm softbox upper left, faint cool mint bounce at right. Hand-crafted detailed studio 3D character, playful, lovable, calm, minimal. Square RGBA asset: actual transparent background, clean anti-aliased edges, no floor, no contact shadow, no cast shadow outside character, no environment, no pedestal, no colored background, absolutely no tile/frame or sticker outline, no type, no lettering, no decorations, no other objects. A single beautifully balanced centered silhouette floating in clear alpha with a little transparent space on all sides. Discard the square beige background from the input.
```

`naiwa-hero-idle.webp`

```text
Make a new relaxed full-body seated idle pose: a slightly chubby little frog comfortably sitting with two small rounded feet forward, the two plump arms rest naturally on the sides of its tummy. A slight curious tilt of the head and an easy contented smile, looking right at us. Slight 3/4 turn, face nearly frontal. The whole character, both feet and both hands fully visible. Cuteness from simple shapes. No waving, no phone. Height at about 85% of square.
```

`naiwa-badge.webp`

```text
For use at 32 pixels as an emblem: a very simple perfectly front-facing close-up of just the big rounded head and small shoulders in a single rounded silhouette, tiny indication of cream bib at the very bottom. The shoulders taper inward and end in a soft continuous rounded convex bottom, a self-contained domed bust with no straight cut edge. NO tile behind it. Friendly open large green and black eyes looking straight at viewer, clearly legible little curved smile, perfectly centered, symmetrical, very simple and bold. No arms, no hands, no feet. About 85% width of the square.
```

### 宠物

按表格顺序使用项目 `desktop/pets/` 下的 `dragon.png`、`clawd.png`、`whale.png`、`cat.png`、`cat.png`、`cat.png` 作为参考。

```text
Use case: identity-preserve. Turn the supplied NaiWa pet into one original collectible desktop sprite in the Prism collection. Use this reference as the exact character identity and proportions: a seated little round yellow frog, very big shiny black eyes with green irises and bright catchlights, rosy cheeks, a happy tiny smile, creamy oval tummy, two small yellow hands resting on belly and two chubby yellow feet forward. Costume gives it a distinct animal identity. Art direction: a premium toy rendered in soft satin 3D clay with the subtle translucency of frosted colored glass, plump simple interlocking shapes, luminous clear candy colors and softly polished highlights on raised forms, softbox key from upper left, little cool mint rim on right, golden bounce under chin. Enchanting, legible at 36px. Very simple uncluttered symmetrical front view, sitting upright looking at viewer. No realistic hair or scales. One full-body sprite centered in square, width or height 86 percent, no part clipped. Genuinely transparent RGBA background with a super clean crisp silhouette. Absolutely no background, no ground, no ground shadow, no tile, no outline, no separate particles, no aura, no typography, no watermark.
```

`pet-codex.webp`

```text
Preserve the little dragon costume, in luminous amethyst lilac with tiny rounded horns, cute little open purple dragon wings on either side, its curved spiked tail, and tiny white fangs.
```

`pet-claude.webp`

```text
Preserve the tangerine and vermilion red little crab costume. Two large unmistakable curved red pincers raised like a crown and tiny red side legs. Its own yellow hands rest peacefully on its cream tummy.
```

`pet-dsh.webp`

```text
Preserve the glossy ocean-blue whale costume, bright azure cap with a little attached twin water spout at the crown, blue whale tail raised on the viewer's right, tiny blue flippers.
```

`pet-agy.webp`

```text
Preserve the cute striped kitten costume in vivid violet with pink inner ears, little whiskers, a tiny pink triangle nose, yellow bell and a striped curled purple tail.
```

`pet-gemini.webp`

```text
Change ONLY the animal costume to a baby arctic FOX hood in translucent glacier turquoise and rich sky BLUE. Two large sharp triangular blue ears with peach interiors, distinctive fluffy sculpted cheek tufts, one bushy curled blue fox tail tipped in white at viewer's right. Simple flat planes of blue around the yellow frog face like a fox hood. No violet, no cat stripes, no whiskers, no collar. Centered and seated.
```

`pet-agent.webp`

```text
Change ONLY the animal costume to a little orchid pink and pastel lavender BUNNY hood. Two unmistakable elongated upright pill-shaped pink-lined rabbit ears, one slightly bent, frame the yellow frog face. A single tiny fluffy white cotton ball of a tail peeks next to the body. No stripes, no cat ears, no whiskers, no collar, no long tail. It is a bunny. Centered and seated.
```
