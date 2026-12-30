# HyperFrames integration

The production bot now supports an opt-in map renderer.

- Set `USE_HYPERFRAMES=1` to render map shots with HyperFrames.
- Leave it unset or set it to `0` to use the original Pillow renderer.
- The bot still creates the Edge TTS audio with its existing narrator and rate; HyperFrames only renders silent map video segments.
- GitHub Actions manual runs expose a HyperFrames choice. Preview-only remains the default.
- The dedicated integration workflow renders a fixed Portugal–Spain test scene from Natural Earth data and uploads an MP4 artifact. It never calls YouTube.

The production workflow has not been enabled by default. The default branch is unchanged.
