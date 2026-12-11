# XNNPACK CPU workflow guidance

This is implementation guidance, not a runnable example. Adapt the model
loading, weights, preprocessing, output interpretation, and API details to the
selected model and ExecuTorch release.

## Illustrative model contract

For TorchVision MobileNetV2, a typical fixed-shape contract is one CPU FP32
tensor in NCHW layout with shape `(1, 3, 224, 224)`. Preprocessing and ImageNet
label ordering must match the selected weights. Save a representative input and
eager output before lowering.

## AOT boundary

The following pseudocode shows the relevant stages. `load_model_and_weights()`
is intentionally a placeholder for project-specific model acquisition and
licensing logic.

```python
model = load_model_and_weights().eval()
example_inputs = (representative_input,)

exported = torch.export.export(model, example_inputs)
edge = to_edge_transform_and_lower(
    exported,
    partitioner=[XnnpackPartitioner()],
)
program = edge.to_executorch()
output_path.write_bytes(program.buffer)
```

Keep the model loader and preprocessing explicit in project code. The calls
above cross three boundaries: PyTorch export, ExecuTorch edge lowering with the
XNNPACK partitioner, and ExecuTorch program packaging.

## Evidence to retain

```text
versions.txt
model-contract.json
representative-input.pt
eager-output.pt
model-xnnpack-fp32.pte
artifact.sha256
delegation.txt
target-run.json
```

`target-run.json` should name the target and runtime, record output comparison,
and include benchmark setup only when benchmarking was requested. Do not treat
one representative sample as an accuracy evaluation.
