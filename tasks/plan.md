# HTML animation export

Deliver `html_render_video` using the existing workspace and export flow. The release plan specifies the inputs, renderer, catalog and installed-package checks. Record the result of each segment in the engine evaluation. [Release plan](../docs/superpowers/plans/2026-12-07-html-animation.md) · [Evaluation](../docs/evaluation/html-animation.md)

## Previous YouTube download pilot

Implement the approved URL-download evaluation as a first-party, optional tool. A public, individual YouTube video with a compatible progressive MP4 can become an ordinary workspace export. Instagram and TikTok require their own successful transfer before joining the catalog. [Evaluation and acceptance criteria](../docs/evaluation/video-download.md)

1. Add a URL-specific declaration and result to the runtime, isolated from the path-based extension contract. Exercise validation, staging, cancellation and offline discovery.
2. Integrate the pinned yt-dlp Python API with a bounded HTTPS transport and locally packaged EJS. Qualify an operator-configured Deno runtime for the JavaScript helper with network permissions disabled. Verify the completed H.264/AAC file before publication and report typed errors for unavailable posts, incompatible streams and exceeded budgets.
3. Add the optional installation, notices and six-language library entry. Exercise discovery with and without the extra and verify language switching and search.
4. Build the wheel and sdist, check installed MCP and browser interfaces on Windows and Linux, and record the results against the individual acceptance criteria.
