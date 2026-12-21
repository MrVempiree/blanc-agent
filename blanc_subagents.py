"""Blanc parallel sub-agents: kai chhote kaam ek saath chalao."""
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
        except Exception as e:  # per-task error, baaki chalte rahenge
            return {"task": task, "result": None, "error": str(e)}

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as ex:
        return list(ex.map(_run, tasks))  # map order banaye rakhta hai


def merge_results(results):
    lines = [f"Saare subtask ho gaye ({len(results)} kaam):", ""]
    for i, r in enumerate(results, 1):
        lines.append(f"{i}. Kaam: {r.get('task')}")
        if r.get("error"):
            lines.append(f"   Galti hui: {r['error']}")
        else:
            lines.append(f"   Jawab: {r.get('result')}")
    return "\n".join(lines)


class ParallelRunner:
    def __init__(self, agent_factory, max_workers=4):
        self.agent_factory = agent_factory
        self.max_workers = max_workers

    def run(self, tasks):
        return merge_results(run_parallel(tasks, self.agent_factory, self.max_workers))
