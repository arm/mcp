---
name: arm-kb-search
description: Use when answering Arm development, installation, compatibility, or architecture questions with the Arm MCP knowledge_base_search tool.
---

# Arm KB Search

Read `knowledge_base_search`'s schema and query the user's actual task. Start with default `k`; use fewer results for a precise follow-up.

A clear environment or requested source can justify first-call filtering. Keep ISA and hardware topics in the query until results establish useful metadata. `product` means publisher; `doc_type` refers to the document’s metadata category. Do not automatically use `doc_type="guide"` just because the user asks for a guide.

For a missing required fact, query that gap. Narrow using returned metadata, including a relevant publisher. Batch independent searches where supported.

Values within a filter field use OR; fields combine with AND. Untagged documents are excluded. Relax unhelpful metadata restrictions while retaining the user's requirements in the query and verifying them against each source.

Stop when required facts and prerequisites are supported. If repeated searches add no evidence, give the supported answer and state the unresolved gap. Optional background should not create extra searches. Cite returned URLs and distinguish inference.
