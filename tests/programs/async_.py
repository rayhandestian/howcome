import asyncio
async def work(n):
    await asyncio.sleep(0)
    return n * 10
async def agen(k):
    for i in range(k):
        yield i + 1
async def main():
    print(await asyncio.gather(work(1), work(2)))
    print([x async for x in agen(3)])
    t = asyncio.create_task(work(7))
    print(await t + 1)
asyncio.run(main())
from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(2) as ex:
    print(list(ex.map(lambda v: v ** 2, [2, 3])), ex.submit(pow, 2, 5).result())
