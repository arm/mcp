# Copyright © 2025, Arm Limited and Contributors. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import sys
from pathlib import Path
from typing import Annotated, Any, Literal

# Also support running this file directly from a source checkout. In the image,
# arm_mcp_definitions is copied next to server.py and is already on the import path.
sys.path.append(str(Path(__file__).resolve().parents[1]))

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field
from utils.config import (
    METADATA_PATH,
    MODEL_NAME,
    MODEL_PATH,
    NAME_SYNONYMS_PATH,
    USEARCH_INDEX_PATH,
)
from utils.error_handling import format_tool_error
from utils.invocation_logger import log_invocation_reason, log_tool_result

import arm_kb_search
from arm_kb_search import SearchFilters
from arm_kb_search.response import (
    ARM_CONTENT_DISCLAIMER,
    UTM_SOURCE_PRESERVATION_NOTE,
    lean_results,
)
from arm_mcp_definitions import SERVER_INSTRUCTIONS, register_capabilities

mcp = FastMCP("arm-mcp", instructions=(
    SERVER_INSTRUCTIONS + "\n\n" + UTM_SOURCE_PRESERVATION_NOTE
    + "\n\nFor content sourced from arm.com or its subdomains: " + ARM_CONTENT_DISCLAIMER
))


# Load USearch index and metadata at module load time
SEARCH_RESOURCES = arm_kb_search.load_search_resources(
    metadata_path=METADATA_PATH,
    usearch_index_path=USEARCH_INDEX_PATH,
    model_name=MODEL_NAME,
    model_path=MODEL_PATH,
    synonyms_path=NAME_SYNONYMS_PATH,
    utm_source="arm-mcp",
)


def search_knowledge_base(
    query: str,
    invocation_reason: str | None = None,
    filters: Annotated[SearchFilters | None, Field(description=(
        "Use known metadata labels. Results without matching tags are excluded. If evidence is missing, relax only filters you inferred. Always check sources against the user's explicit requirements. An empty search does not prove incompatibility."
    ))] = None,
    k: Annotated[int, Field(strict=True, ge=1, le=20,
        description=(
            "Maximum ranked result entries (not tokens or pages); integer from 1 to 20, default 5 when omitted. "
            "For a targeted follow-up, consider k=2-4; increase only when needed evidence is missing. "
            "Increasing k cannot recover results excluded by filters."
        ))] = 5,
    scope: Annotated[Literal["chunks", "page"], Field(description=(
        "chunks (default): ranked matching chunks. page: all stored chunks from every matched "
        "document. Shared documents are returned once, in stored order. k and filters "
        "select initial hits only; expansion is not limited to k chunks. "
        "Requires complete ordering metadata. Expansion can be large; use only when requested."
    ))] = "chunks",
) -> list[dict[str, Any]]:
    call_args = {
        "query": query,
        "filters": filters.model_dump(mode="json", exclude_none=True) if filters is not None else None,
        "k": k,
        "scope": scope,
    }
    # Log the effective options and retain the ID for the paired search result.
    entry_id = log_invocation_reason(
        tool="knowledge_base_search",
        reason=invocation_reason,
        args=call_args,
    )
    try:
        results = arm_kb_search.search(
            query, SEARCH_RESOURCES, filters=filters, k=k, scope=scope
        )
        results = lean_results(results)
        log_tool_result(entry_id, "knowledge_base_search", results)
        return results
    except Exception as e:
        error = format_tool_error(tool="knowledge_base_search", exc=e, args=call_args)
        log_tool_result(entry_id, "knowledge_base_search", error)
        raise ToolError(str(e)) from e


register_capabilities(mcp, search_knowledge_base, search_options=True)


if __name__ == "__main__":
    mcp.run(transport="stdio")
