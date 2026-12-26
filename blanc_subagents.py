"""Blanc parallel sub-agents: run several small tasks at the same time."""
from concurrent.futures import ThreadPoolExecutor


def run_parallel(tasks, agent_factory, max_workers=4):
    tasks = list(tasks)
    if not tasks:
        return []

    def _run(task):
        try:
            agent = agent_factory()
            result = agent.run(task)
            return {"task": task, "result": result, "error": None}
        except Exception as e:  # per-task error; the rest keep running
            return {"task": task, "result": None, "error": str(e)}

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as ex:
        return list(ex.map(_run, tasks))  # map preserves order


def merge_results(results):
    lines = [f"All subtasks are complete ({len(results)} tasks):", ""]
    for i, r in enumerate(results, 1):
        lines.append(f"{i}. Task: {r.get('task')}")
        if r.get("error"):
            lines.append(f"   Error: {r['error']}")
        else:
            lines.append(f"   Result: {r.get('result')}")
    return "\n".join(lines)


class ParallelRunner:
    def __init__(self, agent_factory, max_workers=4):
        self.agent_factory = agent_factory
        self.max_workers = max_workers

    def run(self, tasks):
        return merge_results(run_parallel(tasks, self.agent_factory, self.max_workers))
