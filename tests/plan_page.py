"""The saved plan as the race page draws it (its ``plan-data`` script): the oracle the printed plan, the exports
and the débrief are checked against."""
import json

from httpx import AsyncClient


async def page_plan(client: AsyncClient, route_id: int) -> dict:
    html = (await client.get(f"/simulator/routes/{route_id}")).text
    return json.loads(html.split('id="plan-data">')[1].split("</script>")[0])
