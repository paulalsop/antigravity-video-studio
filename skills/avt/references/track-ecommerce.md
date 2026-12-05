# Track Playbook: Product, E-Commerce & Performance Ads (`ecommerce`)

## Target Scenarios
- **15s–30s Short-Form Performance Ads** (Douyin, Xiaohongshu, TikTok, WeChat Channels)
- **Hero Product Showcase & Feature Breakdown** (Taobao/JD detail page header videos, launch teasers)

## The 15-Second High-Conversion 4-Beat Structure

| Time | Beat | Engine | Mode / Template | Conversion Goal |
| :--- | :--- | :--- | :--- | :--- |
| **0–3s** | **Pain-Point Visual Hook** | `ai_video` (`draft=True` first!) | `first_frame` (product anchored) | Stop the scroll with visceral contrast (old painful product vs sleek hero product) |
| **3–8s** | **100% Locked Product Action Demo** | `ai_video` (`draft=True` → `1080p`) | `first_frame` / `reference` | Demonstrate material sheen, texture, weightlessness, or real usage without morphing logos/shape |
| **8–12s** | **Spec & Trust Callout** | `motion_card` (¥0.00) | `spec_callout` (with real product PNG) | Crisp studio Ken Burns zoom + 3–4 flying feature capsules (zero garbled Chinese specs!) |
| **12–15s** | **Price Contrast & Urgent CTA** | `motion_card` (¥0.00) | `price_cta` | Animated red strikethrough on original price + giant deal price + clear CTA above Douyin safe zone |

## Zero-Waste Product Anchoring Rules
1. **Always ask the merchant for 1–3 real product photos first.** Bind them via `avt_prepare_anchor`.
2. **Prevent Product Clipping**: In vertical `9:16` mode, if the source photo is square or wide, use `crop_mode="blur_pad"` (frosted-glass studio fill) or check framing in the Studio's **Smart First-Frame Aspect Cropper** so packaging edges and product silhouette stay 100% intact when Seedance 2.5 enforces `ratio="adaptive"`.
3. **Draft-First Mandatory**: Always shoot AI ad hooks at `480p` (`draft=True`) first (~¥0.12–¥0.38 per shot). Verify product identity fidelity in the Studio Stage Monitor, then upgrade winning Takes to `1080p` via `avt_upgrade_draft`!

## Platform Safe-Zone Compliance (`9:16`)
- Keep all subtitles and CTA buttons **above the bottom 22%** (Douyin/Xiaohongshu caption & cart zone) and clear of the **right 14%** (like/comment/share column).
- `avt`'s `composer.py` and `price_cta` template enforce these margins automatically, and users can visually verify them with the `📐 9:16 安全框` overlay in the Studio Monitor.
