# Track Playbook: Education & Multi-Chapter Courses (`education`)

## Target Scenarios
- **Micro Knowledge Explainers (30s–90s)**: Parents helping elementary/middle-school kids understand tricky concepts (e.g., *Chicken & Rabbit Problem*, *Fractions*, *Photosynthesis*, *Idiom Stories*).
- **Full Animated Courses (10–45 min, 3–10 Chapters)**: Teachers & course creators producing structured series with consistent virtual host + crisp dynamic chalkboard derivations + MP4 chapter bookmarks.

## Golden Creative Formula (Story + Chalkboard Hybrid)
Never ask an AI video model to write math equations or dense diagrams — it will hallucinate garbled numbers and waste budget. Instead, alternate **AI Storytelling Shots** with **Pure-Code 60fps Motion Cards**:

| Beat | Recommended Engine | Template / Mode | Purpose |
| :--- | :--- | :--- | :--- |
| **1. Relatable Hook & Metaphor** | `ai_video` (Seedance 2.5) | `reference` (locked mascot/teacher) | Turn abstract problem into vivid everyday story (e.g., animals lifting 2 feet at a whistle) |
| **2. Visual Experiment / Demonstration** | `ai_video` (Seedance 2.5) | `reference` or `first_frame` | Show physical intuition visually before introducing symbols |
| **3. Formula / Vertical Derivation** | `motion_card` (¥0.00) | `formula_steps` | Highlight step-by-step calculations with zero character errors, synced to voiceover |
| **4. Knowledge Map / Comparison** | `motion_card` (¥0.00) | `concept_diagram` | Side-by-side comparison or mind-map with optional mascot PiP avatar |
| **5. Quiz Countdown & Mantra Recap** | `motion_card` (¥0.00) | `quiz_recap` | Interactive pause prompt + answer reveal + memorable one-line rhyme |

## Mandatory Pre-Flight Questions
1. **Student age / grade** (drives vocabulary, pacing, and visual metaphor complexity).
2. **Core intuition / life analogy** (propose 1–2 concrete metaphors for approval before scripting).
3. **Art style & virtual host** (e.g., Pixar 3D Owl Professor, Ghibli watercolor, clean flat 3D science).
4. **Length & Voice choice**:
   - Short clip (30–90s) → Native Seedance 2.5 audio is fastest & zero setup.
   - Multi-chapter course (10–45 min) → Recommend `/colab-gpu` CosyVoice 2 voice cloning so the teacher's voice stays 100% identical across all chapters, and enforce **Chapter 1 Pilot Gate** (`pilot_only=True`).

## Aspect Ratio & Subtitle Rules
- Default **`16:9` (`1080p`)** for horizontal courses / Bilibili / iPad / smartboard playback; use `9:16` for Douyin/WeChat Channels micro-lessons.
- Always export **Clean Master + `.srt`** alongside the burned-in `.mp4` so teachers can upload cleanly to MOOC/Bilibili platforms.
