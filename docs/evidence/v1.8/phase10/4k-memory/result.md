# Bang On Pro V1.8 — Long 4K60 Export Peak-Memory Benchmark

- **Platform:** `Darwin arm64`
- **Source timeline:** Real 4K60 (3840×2160 @ `60000/1001`, 68 Mbit/s) T2 full-brief `.kdenlive` project with titles, captions, graphics & `qtblend` compositing.
- **3× duration vs 1× peak RSS ratio:** `1.02×` (PASS — bounded O(1) memory)
- **Low-buffer (`real_time=-1 buffer=8`) RSS saving vs default (`real_time=-2`):** `−544.5 MB` (`3354.0 MB → 2809.5 MB`)

| Run | Duration (s) | Resolution @ FPS | Consumer Props | Elapsed (s) | Peak RSS (MB) | Audio OK |
|---|---|---|---|---|---|---|
| `1x_default` | 46.61 | 3840×2160 @ `60000/1001` | `real_time=-2` | 98.60 | **3354.0** | True |
| `1x_low_buffer` | 46.61 | 3840×2160 @ `60000/1001` | `real_time=-1 buffer=8` | 144.64 | **2809.5** | True |
| `3x_default` | 139.84 | 3840×2160 @ `60000/1001` | `real_time=-2` | 273.92 | **3416.8** | True |
