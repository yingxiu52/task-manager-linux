"""Build and flatten a process parent-child hierarchy for the Processes view."""

from ...core.monitor import ProcessRecord


TreeRow = tuple[ProcessRecord, int, bool, bool]


def build_process_tree(
    processes: list[ProcessRecord],
) -> tuple[list[ProcessRecord], dict[int, list[ProcessRecord]], dict[int, int | None]]:
    """Return roots, child lists, and parent links limited to the supplied snapshot."""
    by_pid = {process.pid: process for process in processes}
    children = {process.pid: [] for process in processes}
    parent_by_pid: dict[int, int | None] = {}
    roots: list[ProcessRecord] = []

    for process in processes:
        parent_pid = process.parent_pid
        if parent_pid == process.pid or parent_pid not in by_pid:
            parent_by_pid[process.pid] = None
            roots.append(process)
            continue

        parent_by_pid[process.pid] = parent_pid
        children[parent_pid].append(process)

    reachable: set[int] = set()

    def mark_reachable(start: ProcessRecord) -> None:
        pending = [start]
        while pending:
            process = pending.pop()
            if process.pid in reachable:
                continue
            reachable.add(process.pid)
            pending.extend(children.get(process.pid, []))

    for root in roots:
        mark_reachable(root)
    for process in processes:
        if process.pid not in reachable:
            # A changing process snapshot can briefly contain a parent cycle.
            # Show that component as a root instead of dropping it from the view.
            parent_by_pid[process.pid] = None
            roots.append(process)
            mark_reachable(process)

    return roots, children, parent_by_pid


def ancestors_of(
    process_ids: set[int], parent_by_pid: dict[int, int | None]
) -> set[int]:
    """Return ancestor process IDs, stopping safely if a cycle is encountered."""
    ancestors: set[int] = set()
    for process_id in process_ids:
        parent_id = parent_by_pid.get(process_id)
        path: set[int] = set()
        while parent_id is not None and parent_id not in path:
            path.add(parent_id)
            ancestors.add(parent_id)
            parent_id = parent_by_pid.get(parent_id)
    return ancestors


def flatten_process_tree(
    processes: list[ProcessRecord],
    roots: list[ProcessRecord],
    children: dict[int, list[ProcessRecord]],
    expanded: dict[int, bool],
) -> list[TreeRow]:
    """Produce visible preorder rows from roots, respecting expansion state."""
    rows: list[TreeRow] = []
    visited: set[int] = set()

    def visit(process: ProcessRecord, depth: int) -> None:
        if process.pid in visited:
            return
        visited.add(process.pid)
        process_children = children.get(process.pid, [])
        is_expanded = bool(process_children) and expanded.get(process.pid, True)
        rows.append((process, depth, bool(process_children), is_expanded))
        if is_expanded:
            for child in process_children:
                visit(child, depth + 1)

    for root in roots:
        visit(root, 0)

    return rows
