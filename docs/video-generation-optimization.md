# Video generation: speed and content quality

This change preserves output resolution, fact validation, script review, and the
existing API request/response shapes. Completed videos are not modified.

- M2 always renders the configured narration range into the prompt, including
  the default 150–170 syllables. The source template's 115–150 recommendation
  previously disagreed with the repair checker and could cause an avoidable call.
- Narration guidance asks for one grounded idea per scene and avoids repeated
  benefits. It does not invent facts to fill duration.
- An advisory-only repair that moves narration farther from its target is rejected
  in favor of the structurally valid initial script. Explicit QA and structural
  errors still require repair.
- Optional design AI has a 25-second total budget, including retries. On timeout
  the existing local palettes, scene headlines, and layout fallback are used.
  User cancellation is not swallowed. This budget is not an end-to-end deadline.
- A design statistic must contain a number and match approved wording from the
  same scene. Unsupported statistics are removed and the stat layout is replaced.
  This checks numeric callouts only, not semantic truth of every AI-written title.

## Verification

Run from `backend/services/worker`:

```powershell
.\.venv\Scripts\python -m pytest tests/m2/test_generate.py tests/m2/test_repair.py tests/m2/test_assets_match.py tests/test_design_quality.py tests/api/test_gemini_generator.py --basetemp=.pytest-tmp-video-opt -q
```

The tests exercise length consistency, repair regression, timeout cancellation,
fallback usability, and same-scene statistics. No live AI or Azure job is started.
`postman/simulations/video-design.sim.yaml` supplies a slow HTTP dependency for
transport-level cancellation verification. It is a caller-owned fault fixture.

From the repository root, run in separate terminals:

```powershell
postman simulation run postman/simulations/video-design.sim.yaml --port 57439 --no-history --output ndjson
.\backend\services\worker\.venv\Scripts\python postman/verify_design_budget.py
```

Observed locally: 237 M2/API/design tests passed (9 historical contract-hash cases
deselected). The slow HTTP fixture returned a usable local design before its delayed
AI response. Existing contract hash mismatches were not changed by this work.

## Rollout and limits

Deploy the updated backend to Render for M2 and design changes. Rebuild and deploy
the worker image before expecting corresponding code to be available in Azure.
Do not run database migrations for this change. Provider/model settings remain
unchanged. No warm runner or larger Azure allocation is enabled.

A three-minute video target still requires measuring a fresh run: Azure previously
needed about 75 seconds for startup, and upstream AI latency is not controlled here.
The 25-second fallback improves bounded waiting; it cannot guarantee a finished MP4
in three minutes. Keep the existing diagnostic `sleep 300` in mind when measuring
container lifetime: it occurs after Python exits and is separate from video latency.
