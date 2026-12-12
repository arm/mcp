# Official sources and version boundaries

Use these sources to make decisions; do not copy API fragments across release
versions without checking the page version.

- Current ExecuTorch getting started and system requirements:
  <https://docs.pytorch.org/executorch/stable/getting-started.html>
- Quick-start and backend selection:
  <https://docs.pytorch.org/executorch/stable/pathway-quickstart.html>
- Export and lowering:
  <https://docs.pytorch.org/executorch/stable/using-executorch-export.html>
- API lifecycle:
  <https://docs.pytorch.org/executorch/stable/api-life-cycle.html>
- Runtime integration:
  <https://docs.pytorch.org/executorch/stable/runtime-overview.html>
- XNNPACK backend:
  <https://docs.pytorch.org/executorch/stable/ios-xnnpack.html>
- Arm Ethos-U backend:
  <https://docs.pytorch.org/executorch/stable/tutorial-arm-ethos-u.html>
- Android runtime:
  <https://docs.pytorch.org/executorch/stable/using-executorch-android.html>
- Arm course overview and pinned exercises:
  <https://learn.arm.com/courses/executorch-on-arm/>

The Arm course intentionally contains two version tracks at the reviewed
revision (`1045d5161effcf8df08ffbb734109118f1beab28`): Modules 1-3 pin
ExecuTorch 1.3.1 with PyTorch 2.12.1; Module 4 uses the ExecuTorch 1.5.0 source
release for Ethos-U. Preserve those complete environments only when reproducing
the corresponding lab. New work should start from one current stable release.

