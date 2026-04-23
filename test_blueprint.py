import asyncio
import httpx
import os
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("CARDTRADER_API_KEY")

async def main():
    url = "https://api.cardtrader.com/api/v2/blueprints/244680"
    headers = {"Authorization": f"Bearer {API_KEY}", "Accept": "application/json"}
    async with httpx.AsyncClient() as client:
        resp = await client.get(url, headers=headers)
        print(resp.json())

if __name__ == "__main__":
    asyncio.run(main())
