"""Run against a disposable Temporal development server and an isolated database."""

import asyncio, os, uuid
import main, worker
from temporalio.client import Client
from temporalio.worker import Worker


async def test():
    c = await Client.connect(os.environ["TEMPORAL"])
    key = uuid.uuid4().hex
    main.change(key, "test")
    async with Worker(
        c, task_queue=key, workflows=[worker.Operations], activities=[worker.cycle]
    ):
        handle = await c.start_workflow(worker.Operations.run, id=key, task_queue=key)
        try:
            for i in range(50):
                await asyncio.sleep(0.25)
                with main.db() as q:
                    if q(
                        "SELECT count(*) FROM jobs WHERE tenant=? AND status='review'",
                        (key,),
                    ).fetchone()[0]:
                        print(main.d.slug, "Temporal passed", flush=True)
                        return
            raise TimeoutError("cycle did not finish")
        finally:
            await handle.cancel()


if __name__ == "__main__":
    asyncio.run(test())
