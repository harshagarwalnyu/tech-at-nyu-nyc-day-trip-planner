"""
Route optimizer: finds the best visiting order for a set of locations.

Scope: the planner caps inputs at max_locations_per_day (default 8). With the
subset-clip step, the TSP solver never sees more than 8 locations, so brute-force
(8! = 40,320 permutations) is guaranteed-optimal and runs in <100ms. That
replaces ~600 lines of OR-Tools and NN+2-opt machinery that were never exercised
at realistic input sizes.
"""
from __future__ import annotations

import itertools
import logging
from typing import Optional

from models import TransitMatrix

logger = logging.getLogger(__name__)


class RouteOptimizer:
    """Finds the optimal visiting order for a set of locations."""

    def optimize(
        self,
        transit_matrix: TransitMatrix,
        time_windows: Optional[list[tuple[int, int]]] = None,
        start_index: Optional[int] = None,
        max_locations: Optional[int] = None,
        must_include_names: list[str] | None = None,
        all_location_names: list[str] | None = None,
    ) -> list[int]:
        """Return the optimal order of location indices.

        must_include_names: location names that must never be dropped in subset
        selection (the user marked them as must-see). They are treated as fixed
        seeds before the greedy cluster-selection runs.
        """
        n = len(transit_matrix.locations)
        if n <= 1:
            return list(range(n))

        duration_matrix = self._build_duration_matrix(transit_matrix)

        # Resolve must-include names → indices in this transit matrix.
        must_indices: list[int] = []
        if must_include_names and all_location_names:
            must_lower = {m.lower().strip() for m in must_include_names}
            for idx, name in enumerate(transit_matrix.locations):
                if name.lower().strip() in must_lower:
                    must_indices.append(idx)

        if max_locations and n > max_locations:
            indices = self._select_best_subset(
                duration_matrix, n, max_locations, start_index,
                must_indices=must_indices,
            )
            sub_matrix = [[duration_matrix[i][j] for j in indices] for i in indices]
            sub_start = 0 if start_index is not None else None
            optimal_sub = self._brute_force(sub_matrix, sub_start)
            return [indices[i] for i in optimal_sub]

        return self._brute_force(duration_matrix, start_index)

    def _build_duration_matrix(self, transit_matrix: TransitMatrix) -> list[list[int]]:
        n = len(transit_matrix.locations)
        matrix = []
        for i in range(n):
            row = []
            for j in range(n):
                if i == j:
                    row.append(0)
                else:
                    leg = transit_matrix.matrix[i][j]
                    row.append(leg.duration_minutes if leg else 9999)
            matrix.append(row)
        return matrix

    def _brute_force(
        self,
        duration_matrix: list[list[int]],
        start_index: Optional[int] = None,
    ) -> list[int]:
        """Exhaustive permutation search. O(n!) — safe for n ≤ 8."""
        n = len(duration_matrix)
        indices = list(range(n))

        def _route_cost(route: list[int]) -> int:
            return sum(duration_matrix[route[i]][route[i + 1]] for i in range(len(route) - 1))

        best_route: list[int] = []
        best_cost = float("inf")

        if start_index is not None:
            remaining = [i for i in indices if i != start_index]
            for perm in itertools.permutations(remaining):
                route = [start_index] + list(perm)
                cost = _route_cost(route)
                if cost < best_cost:
                    best_cost = cost
                    best_route = route
        else:
            for perm in itertools.permutations(indices):
                route = list(perm)
                cost = _route_cost(route)
                if cost < best_cost:
                    best_cost = cost
                    best_route = route

        return best_route

    def _select_best_subset(
        self,
        duration_matrix: list[list[int]],
        n: int,
        max_locations: int,
        start_index: Optional[int] = None,
        must_indices: list[int] | None = None,
    ) -> list[int]:
        """Pick the tightest geographic cluster when too many locations are requested.

        must_indices are pinned into the selected set before any greedy
        selection runs — they are never dropped regardless of cluster cost.
        """
        if n <= max_locations:
            return list(range(n))

        fixed: list[int] = []
        if start_index is not None:
            fixed.append(start_index)
        # Pin must-see locations into fixed set (deduplicated).
        for idx in (must_indices or []):
            if idx not in fixed:
                fixed.append(idx)
        candidates = [i for i in range(n) if i not in fixed]
        remaining_slots = max_locations - len(fixed)

        if len(candidates) > 12:
            return self._greedy_subset(duration_matrix, candidates, fixed, remaining_slots)

        best_subset: list[int] = []
        best_total = float("inf")
        for combo in itertools.combinations(candidates, remaining_slots):
            subset = fixed + list(combo)
            total = sum(
                duration_matrix[i][j] for i in subset for j in subset if i != j
            )
            if total < best_total:
                best_total = total
                best_subset = subset
        return best_subset

    def _greedy_subset(
        self,
        duration_matrix: list[list[int]],
        candidates: list[int],
        fixed: list[int],
        remaining_slots: int,
    ) -> list[int]:
        selected = list(fixed)
        if not selected:
            best_start = min(
                candidates,
                key=lambda c: sum(duration_matrix[c][j] for j in candidates if j != c),
            )
            selected.append(best_start)
            remaining_slots -= 1

        remaining = [c for c in candidates if c not in selected]
        for _ in range(remaining_slots):
            if not remaining:
                break
            best = min(
                remaining,
                key=lambda c: sum(duration_matrix[c][s] for s in selected) / len(selected),
            )
            selected.append(best)
            remaining.remove(best)
        return selected


optimizer = RouteOptimizer()
