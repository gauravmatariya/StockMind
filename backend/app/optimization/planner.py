"""Constrained purchase-plan optimization using HiGHS MILP and deterministic fallback."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import highspy

from app.contracts import (
    ConstrainedPlanInput,
    ConstrainedPlanResult,
    RecommendationStatus,
    ReplenishmentLineResult,
    ReplenishmentSkuInput,
    SupplierPolicyInput,
)
from app.domain.calendar import MON_TO_SAT_MASK
from app.domain.exceptions import CurrencyMismatchError
from app.domain.replenishment import _ceil_packs, project_sku_replenishment

_ZERO = Decimal("0")


@dataclass(frozen=True)
class _EligibleLine:
    orig_index: int
    item: ReplenishmentSkuInput
    result: ReplenishmentLineResult
    max_packs: int
    min_packs: int
    pack_cost_minor: int
    pack_base_units: float
    shortfall_base: float
    safety_need_base: float


def _pack_cost_minor(item: ReplenishmentSkuInput) -> int:
    assert item.unit_cost_minor is not None
    eff_unit_cost = item.unit_cost_minor + item.landed_charge_per_unit_minor
    return int(
        (item.pack_size_units * Decimal(eff_unit_cost)).to_integral_value(rounding=ROUND_HALF_UP)
    )


def _line_marginal_benefit(line: _EligibleLine, packs: int) -> float:
    if packs <= 0:
        return 0.0
    units = min(float(line.result.raw_need_base), packs * line.pack_base_units)
    short_covered = min(units, line.shortfall_base)
    buf_covered = min(max(0.0, units - short_covered), line.safety_need_base)
    return line.result.priority_score * (short_covered * 1.0 + buf_covered * 0.5)


def _validate_hard_constraints(
    eligible: list[_EligibleLine],
    packs_by_k: list[int],
    supplier_map: dict[str, SupplierPolicyInput],
    budget_minor: int | None,
) -> bool:
    if len(packs_by_k) != len(eligible):
        return False
    spend_by_supplier: dict[str, int] = {}
    total_line_spend = 0

    for line, packs in zip(eligible, packs_by_k, strict=True):
        if packs < 0 or packs > line.max_packs:
            return False
        if packs > 0 and packs < line.min_packs:
            return False
        cost = packs * line.pack_cost_minor
        total_line_spend += cost
        sup_code = line.item.supplier_code
        if packs > 0 and sup_code is not None:
            spend_by_supplier[sup_code] = spend_by_supplier.get(sup_code, 0) + cost

    landed_total = 0
    for sup_code, sup_spend in spend_by_supplier.items():
        policy = supplier_map.get(sup_code)
        if policy is None:
            continue
        if sup_spend < policy.min_order_value_minor:
            return False
        landed_total += policy.landed_charge_minor

    if budget_minor is not None and (total_line_spend + landed_total) > budget_minor:
        return False
    return True


def _solve_highs_milp(
    eligible: list[_EligibleLine],
    supplier_map: dict[str, SupplierPolicyInput],
    budget_minor: int | None,
    solver_timeout_ms: int,
) -> list[int] | None:
    if solver_timeout_ms <= 0:
        return None

    try:
        h = highspy.Highs()
        h.silent()
        h.setOptionValue("time_limit", max(0.05, solver_timeout_ms / 1000.0))
        h.setOptionValue("threads", 1)
        h.setOptionValue("random_seed", 42)
        h.setOptionValue("mip_rel_gap", 0.0)
        h.changeObjectiveSense(highspy.ObjSense.kMaximize)

        p_vars: list[Any] = []
        z_vars: list[Any] = []
        sup_lines: dict[str, list[int]] = {}

        for k, line in enumerate(eligible):
            p_k = h.addVariable(
                lb=0.0,
                ub=float(line.max_packs),
                obj=-1e-9,
                type=highspy.HighsVarType.kInteger,
                name=f"p_{k}",
            )
            z_k = h.addBinary(obj=1e-7 * max(1.0, line.result.priority_score), name=f"z_{k}")
            u_short = h.addVariable(
                lb=0.0,
                ub=line.shortfall_base,
                obj=line.result.priority_score * 1.0,
                name=f"u_short_{k}",
            )
            u_buf = h.addVariable(
                lb=0.0,
                ub=line.safety_need_base,
                obj=line.result.priority_score * 0.5,
                name=f"u_buf_{k}",
            )

            h.addConstr(p_k - float(line.min_packs) * z_k >= 0.0, name=f"moq_{k}")
            h.addConstr(p_k - float(line.max_packs) * z_k <= 0.0, name=f"upper_{k}")
            h.addConstr(
                u_short + u_buf - line.pack_base_units * p_k <= 0.0,
                name=f"cover_{k}",
            )

            p_vars.append(p_k)
            z_vars.append(z_k)
            if line.item.supplier_code is not None:
                sup_lines.setdefault(line.item.supplier_code, []).append(k)

        y_vars: dict[str, Any] = {}
        for sup_code, k_indices in sup_lines.items():
            policy = supplier_map.get(sup_code)
            if policy is None or (
                policy.min_order_value_minor <= 0 and policy.landed_charge_minor <= 0
            ):
                continue
            y_s = h.addBinary(obj=0.0, name=f"y_{sup_code}")
            y_vars[sup_code] = y_s
            for k in k_indices:
                h.addConstr(z_vars[k] - y_s <= 0.0, name=f"sup_link_{sup_code}_{k}")
            h.addConstr(
                y_s - sum(z_vars[k] for k in k_indices) <= 0.0,
                name=f"sup_active_{sup_code}",
            )
            if policy.min_order_value_minor > 0:
                h.addConstr(
                    sum(float(eligible[k].pack_cost_minor) * p_vars[k] for k in k_indices)
                    - float(policy.min_order_value_minor) * y_s
                    >= 0.0,
                    name=f"sup_mov_{sup_code}",
                )

        if budget_minor is not None:
            budget_expr = sum(
                float(line.pack_cost_minor) * p_vars[k] for k, line in enumerate(eligible)
            )
            if y_vars:
                budget_expr = budget_expr + sum(
                    float(supplier_map[sup_code].landed_charge_minor) * y_s
                    for sup_code, y_s in y_vars.items()
                    if supplier_map[sup_code].landed_charge_minor > 0
                )
            h.addConstr(budget_expr <= float(budget_minor), name="budget_cap")

        h.run()
        status = h.getModelStatus()
        info = h.getInfo()
        has_primal = (
            info.primal_solution_status == highspy.SolutionStatus.kSolutionStatusFeasible
        )
        if status not in (highspy.HighsModelStatus.kOptimal, highspy.HighsModelStatus.kTimeLimit):
            if not has_primal:
                return None
        if not has_primal:
            return None

        sol_packs = [max(0, int(round(float(h.val(p_k))))) for p_k in p_vars]
        if not _validate_hard_constraints(eligible, sol_packs, supplier_map, budget_minor):
            return None
        return sol_packs
    except Exception:
        return None


def _solve_greedy_fallback(
    eligible: list[_EligibleLine],
    supplier_map: dict[str, SupplierPolicyInput],
    budget_minor: int | None,
) -> list[int]:
    """Deterministic marginal-benefit-per-rupee packing fallback verifying all hard constraints."""
    packs = [0] * len(eligible)
    if budget_minor is not None and budget_minor < 0:
        return packs

    remaining = budget_minor if budget_minor is not None else 10**18
    active_suppliers: set[str] = set()

    def _sup_landed(sup_code: str | None) -> int:
        if sup_code is None or sup_code in active_suppliers:
            return 0
        pol = supplier_map.get(sup_code)
        return pol.landed_charge_minor if pol is not None else 0

    def _sup_mov(sup_code: str | None) -> int:
        if sup_code is None or sup_code in active_suppliers:
            return 0
        pol = supplier_map.get(sup_code)
        return pol.min_order_value_minor if pol is not None else 0

    # Group lines by supplier for supplier-level MOV feasibility if needed.
    lines_by_sup: dict[str | None, list[int]] = {}
    for k, line in enumerate(eligible):
        lines_by_sup.setdefault(line.item.supplier_code, []).append(k)

    # First pass: try activating lines/suppliers ranked by benefit per unit cost.
    ranked_k = sorted(
        range(len(eligible)),
        key=lambda k: (
            -(
                _line_marginal_benefit(eligible[k], eligible[k].min_packs)
                / max(
                    1,
                    eligible[k].min_packs * eligible[k].pack_cost_minor
                    + _sup_landed(eligible[k].item.supplier_code),
                )
            ),
            -eligible[k].result.priority_score,
            eligible[k].result.earliest_shortfall_date or eligible[k].item.as_of_date,
            eligible[k].item.sku,
            eligible[k].item.location_code,
        ),
    )

    for k in ranked_k:
        if packs[k] > 0:
            continue
        line = eligible[k]
        sup_code = line.item.supplier_code
        landed = _sup_landed(sup_code)
        mov = _sup_mov(sup_code)
        min_cost = line.min_packs * line.pack_cost_minor

        if sup_code is not None and sup_code not in active_suppliers and mov > 0 and min_cost < mov:
            # Build minimum feasible supplier bundle meeting MOV.
            bundle_packs: dict[int, int] = {k: line.min_packs}
            bundle_cost = min_cost
            other_ks = [j for j in lines_by_sup.get(sup_code, []) if j != k and packs[j] == 0]
            other_ks.sort(
                key=lambda j: (
                    -(
                        _line_marginal_benefit(eligible[j], eligible[j].min_packs)
                        / max(1, eligible[j].min_packs * eligible[j].pack_cost_minor)
                    ),
                    eligible[j].item.sku,
                )
            )
            for j in other_ks:
                if bundle_cost >= mov:
                    break
                ej = eligible[j]
                bundle_packs[j] = ej.min_packs
                bundle_cost += ej.min_packs * ej.pack_cost_minor
            # Top up packs in bundle if still < mov.
            while bundle_cost < mov:
                best_j = None
                best_ratio = -1.0
                for j in list(bundle_packs.keys()):
                    ej = eligible[j]
                    if bundle_packs[j] >= ej.max_packs:
                        continue
                    delta_b = _line_marginal_benefit(
                        ej, bundle_packs[j] + 1
                    ) - _line_marginal_benefit(ej, bundle_packs[j])
                    ratio = delta_b / max(1, ej.pack_cost_minor)
                    if ratio > best_ratio:
                        best_ratio = ratio
                        best_j = j
                if best_j is None:
                    break
                bundle_packs[best_j] += 1
                bundle_cost += eligible[best_j].pack_cost_minor

            if bundle_cost >= mov and (bundle_cost + landed) <= remaining:
                for j, p_val in bundle_packs.items():
                    packs[j] = p_val
                remaining -= bundle_cost + landed
                active_suppliers.add(sup_code)
            continue

        total_act_cost = min_cost + landed
        if min_cost >= mov and total_act_cost <= remaining:
            packs[k] = line.min_packs
            remaining -= total_act_cost
            if sup_code is not None:
                active_suppliers.add(sup_code)

    # Second pass: add marginal packs greedily while budget permits.
    while True:
        best_choice: tuple[float, float, str, int, int, int] | None = None
        for k, line in enumerate(eligible):
            if packs[k] >= line.max_packs:
                continue
            step_packs = 1 if packs[k] > 0 else line.min_packs
            sup_code = line.item.supplier_code
            landed = _sup_landed(sup_code) if packs[k] == 0 else 0
            mov = _sup_mov(sup_code) if packs[k] == 0 else 0
            step_cost = step_packs * line.pack_cost_minor
            if step_cost < mov or (step_cost + landed) > remaining:
                continue
            marginal_b = _line_marginal_benefit(
                line, packs[k] + step_packs
            ) - _line_marginal_benefit(line, packs[k])
            if marginal_b <= 0.0 and line.pack_cost_minor > 0:
                continue
            ratio = marginal_b / max(1, step_cost + landed)
            cand = (
                ratio,
                line.result.priority_score,
                line.item.sku,
                -k,
                step_packs,
                step_cost + landed,
            )
            if best_choice is None or cand[:4] > best_choice[:4]:
                best_choice = cand
        if best_choice is None:
            break
        k_win = -best_choice[3]
        step_packs = best_choice[4]
        total_step_cost = best_choice[5]
        packs[k_win] += step_packs
        remaining -= total_step_cost
        sup_code = eligible[k_win].item.supplier_code
        if sup_code is not None:
            active_suppliers.add(sup_code)

    return packs


def optimize_purchase_plan(
    plan_input: ConstrainedPlanInput,
    *,
    working_days_mask: int = MON_TO_SAT_MASK,
    use_india_holidays: bool = True,
    force_greedy_fallback: bool = False,
) -> ConstrainedPlanResult:
    """Optimize a multi-SKU constrained purchase plan with HiGHS MILP and deterministic fallback."""
    for item in plan_input.items:
        if item.currency != plan_input.currency:
            raise CurrencyMismatchError(
                f"SKU {item.sku} currency '{item.currency}' does not match "
                f"plan currency '{plan_input.currency}'."
            )
    for sup in plan_input.suppliers:
        if sup.currency != plan_input.currency:
            raise CurrencyMismatchError(
                f"Supplier {sup.supplier_code} currency '{sup.currency}' does not match "
                f"plan currency '{plan_input.currency}'."
            )

    supplier_map = {s.supplier_code: s for s in plan_input.suppliers}
    base_results = [
        project_sku_replenishment(
            item,
            working_days_mask=working_days_mask,
            use_india_holidays=use_india_holidays,
        )
        for item in plan_input.items
    ]

    eligible: list[_EligibleLine] = []
    final_results = [res.model_copy(deep=True) for res in base_results]
    deferred_summary: list[dict[str, Any]] = []

    unconstrained_line_spend = 0
    unconstrained_active_suppliers: set[str] = set()

    for idx, (item, res) in enumerate(zip(plan_input.items, final_results, strict=True)):
        if res.raw_need_base <= _ZERO:
            continue
        if item.unit_cost_minor is None:
            res.recommended_order_qty = _ZERO
            res.packs_ordered = 0
            res.line_cost_minor = 0
            res.status_flag = RecommendationStatus.BLOCKED_MISSING_COST
            res.explanation["blocked_reason"] = (
                "Missing unit_cost_minor blocks budgeted allocation."
            )
            continue

        p_cost = _pack_cost_minor(item)
        min_packs = max(1, _ceil_packs(item.moq_units, item.pack_size_units))
        max_packs = max(min_packs, res.packs_ordered)
        shortfall_base = float(
            max(_ZERO, res.expected_demand_h - res.available_stock - res.eligible_inbound)
        )
        safety_need_base = max(0.0, float(res.raw_need_base) - shortfall_base)

        unconstrained_line_spend += res.packs_ordered * p_cost
        if item.supplier_code is not None:
            unconstrained_active_suppliers.add(item.supplier_code)

        eligible.append(
            _EligibleLine(
                orig_index=idx,
                item=item,
                result=res,
                max_packs=max_packs,
                min_packs=min_packs,
                pack_cost_minor=p_cost,
                pack_base_units=float(item.pack_size_units * item.unit_conversion_factor),
                shortfall_base=shortfall_base,
                safety_need_base=safety_need_base,
            )
        )

    unconstrained_landed = sum(
        supplier_map[s].landed_charge_minor
        for s in unconstrained_active_suppliers
        if s in supplier_map
    )
    total_unconstrained_cost_minor = unconstrained_line_spend + unconstrained_landed

    has_mov_constraint = any(
        supplier_map[s].min_order_value_minor > 0
        for s in unconstrained_active_suppliers
        if s in supplier_map
    )

    if not eligible:
        feasible = plan_input.budget_minor is None or plan_input.budget_minor >= 0
        return ConstrainedPlanResult(
            currency=plan_input.currency,
            budget_minor=plan_input.budget_minor,
            total_unconstrained_cost_minor=0,
            total_funded_cost_minor=0,
            remaining_budget_minor=plan_input.budget_minor,
            solver_used="unconstrained",
            is_feasible=feasible,
            infeasibility_reason=None if feasible else "Budget cannot be negative.",
            lines=final_results,
            deferred_summary=[],
        )

    if plan_input.budget_minor is not None and plan_input.budget_minor < 0:
        for line in eligible:
            res = final_results[line.orig_index]
            res.recommended_order_qty = _ZERO
            res.packs_ordered = 0
            res.line_cost_minor = 0
            res.status_flag = RecommendationStatus.INFEASIBLE
            deferred_summary.append(
                {
                    "sku": res.sku,
                    "location_code": res.location_code,
                    "unconstrained_order_qty": str(res.unconstrained_order_qty),
                    "reason": "Negative budget ceiling.",
                }
            )
        return ConstrainedPlanResult(
            currency=plan_input.currency,
            budget_minor=plan_input.budget_minor,
            total_unconstrained_cost_minor=total_unconstrained_cost_minor,
            total_funded_cost_minor=0,
            remaining_budget_minor=plan_input.budget_minor,
            solver_used="unconstrained",
            is_feasible=False,
            infeasibility_reason="Budget cannot be negative.",
            lines=final_results,
            deferred_summary=deferred_summary,
        )

    if plan_input.budget_minor is None and not has_mov_constraint:
        return ConstrainedPlanResult(
            currency=plan_input.currency,
            budget_minor=None,
            total_unconstrained_cost_minor=total_unconstrained_cost_minor,
            total_funded_cost_minor=total_unconstrained_cost_minor,
            remaining_budget_minor=None,
            solver_used="unconstrained",
            is_feasible=True,
            infeasibility_reason=None,
            lines=final_results,
            deferred_summary=[],
        )

    solved_packs: list[int] | None = None
    solver_used = "highs_milp"
    if not force_greedy_fallback:
        solved_packs = _solve_highs_milp(
            eligible=eligible,
            supplier_map=supplier_map,
            budget_minor=plan_input.budget_minor,
            solver_timeout_ms=plan_input.solver_timeout_ms,
        )
    if solved_packs is None:
        solver_used = "deterministic_greedy_fallback"
        solved_packs = _solve_greedy_fallback(
            eligible=eligible,
            supplier_map=supplier_map,
            budget_minor=plan_input.budget_minor,
        )

    funded_line_spend = 0
    funded_suppliers: set[str] = set()
    funded_line_count = 0

    for line, p_val in zip(eligible, solved_packs, strict=True):
        res = final_results[line.orig_index]
        if p_val > 0:
            funded_line_count += 1
            res.packs_ordered = p_val
            res.recommended_order_qty = Decimal(p_val) * line.item.pack_size_units
            res.line_cost_minor = p_val * line.pack_cost_minor
            funded_line_spend += res.line_cost_minor
            if line.item.supplier_code is not None:
                funded_suppliers.add(line.item.supplier_code)
            if p_val < line.max_packs:
                res.explanation["partially_funded_due_to_budget"] = True
                res.explanation["unfunded_packs"] = line.max_packs - p_val
                deferred_summary.append(
                    {
                        "sku": res.sku,
                        "location_code": res.location_code,
                        "unconstrained_order_qty": str(res.unconstrained_order_qty),
                        "funded_order_qty": str(res.recommended_order_qty),
                        "reason": "Partially funded within budget constraint.",
                    }
                )
        else:
            res.packs_ordered = 0
            res.recommended_order_qty = _ZERO
            res.line_cost_minor = 0
            res.status_flag = RecommendationStatus.DEFERRED
            deferred_summary.append(
                {
                    "sku": res.sku,
                    "location_code": res.location_code,
                    "unconstrained_order_qty": str(res.unconstrained_order_qty),
                    "funded_order_qty": "0",
                    "reason": "Deferred due to budget or supplier minimum-order-value constraint.",
                }
            )

    funded_landed = sum(
        supplier_map[s].landed_charge_minor for s in funded_suppliers if s in supplier_map
    )
    total_funded_cost_minor = funded_line_spend + funded_landed
    remaining_budget_minor = (
        plan_input.budget_minor - total_funded_cost_minor
        if plan_input.budget_minor is not None
        else None
    )

    is_feasible = True
    infeasibility_reason: str | None = None
    if funded_line_count == 0 and eligible:
        is_feasible = False
        min_activation_costs = []
        for line in eligible:
            pol = supplier_map.get(line.item.supplier_code or "")
            mov = pol.min_order_value_minor if pol is not None else 0
            landed = pol.landed_charge_minor if pol is not None else 0
            min_activation_costs.append(max(line.min_packs * line.pack_cost_minor, mov) + landed)
        min_needed = min(min_activation_costs) if min_activation_costs else 0
        if plan_input.budget_minor is not None:
            infeasibility_reason = (
                f"Budget {plan_input.budget_minor} minor units is insufficient for minimum "
                f"pack/MOQ/supplier spend of any eligible SKU (minimum required: "
                f"{min_needed} minor units)."
            )
        else:
            infeasibility_reason = (
                "No eligible SKU satisfies supplier minimum order value constraints."
            )
        for line in eligible:
            final_results[line.orig_index].status_flag = RecommendationStatus.INFEASIBLE

    return ConstrainedPlanResult(
        currency=plan_input.currency,
        budget_minor=plan_input.budget_minor,
        total_unconstrained_cost_minor=total_unconstrained_cost_minor,
        total_funded_cost_minor=total_funded_cost_minor,
        remaining_budget_minor=remaining_budget_minor,
        solver_used=solver_used,
        is_feasible=is_feasible,
        infeasibility_reason=infeasibility_reason,
        lines=final_results,
        deferred_summary=deferred_summary,
    )
