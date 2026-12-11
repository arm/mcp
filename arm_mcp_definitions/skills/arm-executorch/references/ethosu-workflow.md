# Ethos-U workflow reference

Use this reference only for Cortex-M plus Ethos-U deployments. Follow the
documentation for the selected ExecuTorch release; Arm backend setup, compile
specifications, and runner flags can change between releases.

## Required target contract

Record these values together and reuse them at lowering and runtime build time:

- target CPU, such as Cortex-M55 or Cortex-M85;
- Ethos-U configuration, such as `ethos-u55-128`;
- system configuration;
- memory mode;
- input and output shapes, dtypes, layouts, quantization parameters, and binary
  serialization;
- FVP platform or physical board.

A `.pte` built for one combination is not evidence for another combination.

## AOT boundaries

The expected shape is:

```text
PyTorch oracle
  -> representative calibration
  -> EthosUQuantizer / PT2E conversion
  -> torch.export
  -> EthosUPartitioner with exact compile spec
  -> TOSA and Vela compilation
  -> ExecuTorch .pte
```

Inspect delegation and compiler diagnostics. Preserve the host oracle and
quantized comparison result before building the target runner.

## Runtime boundaries

Build the standalone Arm executor runner from the same pinned ExecuTorch source
and with the same target configuration used during lowering. Then:

1. serialize a representative input according to the model contract;
2. run the executable on the selected FVP or board;
3. retain UART and runtime logs plus raw output tensors;
4. decode the output with the same labels and postprocessing as the oracle;
5. compare the application result, not only process exit status.

FVP execution validates functional integration. It does not establish latency,
energy, or memory behavior on physical silicon.

## Evidence to retain

```text
versions-and-commits.txt
model-contract.json
calibration-manifest.json
quantized-oracle-result.json
delegation-and-vela.log
model-ethosu.pte
artifact.sha256
runner-build.log
fvp-command.txt
fvp-uart.log
raw-output.bin
decoded-output.json
```

