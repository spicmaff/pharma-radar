import os
import sys
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from catalog import CATALOG
from models import Inputs,simulate
from store import db,now

mcp=FastMCP("Pharma Radar",host="127.0.0.1",port=int(os.environ.get("RADAR_MCP_PORT","8927")),stateless_http=True,json_response=True)
READ=ToolAnnotations(readOnlyHint=True,destructiveHint=False,idempotentHint=True,openWorldHint=False)
@mcp.tool(annotations=READ)
def list_public_assets() -> list[dict]:
    """List the curated public drug dossiers available on this pilot."""
    return [dict(id=k,name=v['name'],indication=v['indication']) for k,v in CATALOG.items()]
@mcp.tool(annotations=READ)
def get_public_evidence(asset_id:str) -> dict:
    """Get public endpoint results, provenance hashes and trial identifiers for a curated asset."""
    if asset_id not in CATALOG: raise ValueError("Unknown public asset")
    from export_rights import denied_hashes
    from curated_evidence import public_evidence
    with db() as c:
        c.execute('BEGIN')
        return public_evidence(c,asset_id,denied_hashes(),now())
@mcp.tool(annotations=READ)
def calculate_scenario(assumptions:Inputs) -> dict:
    """Calculate an illustrative Russian-market scenario from supplied assumptions, in RUB, without saving it."""
    return simulate(assumptions.model_dump())
from public_tools import register
register(mcp)

if __name__=="__main__":
    mcp.run(transport="stdio" if "--stdio" in sys.argv else "streamable-http")

