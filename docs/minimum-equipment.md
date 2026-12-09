# Deferred: minimum infrastructure optimisation

Not implemented in this change. Preserve the existing single-relocation optimiser.

Future problem: choose the minimum number of additional primary controllers and repeaters, reusing installed always-listening routing nodes; fixed endpoint locations, candidate outlet/controller positions, network assignment, EU classic compatibility, bidirectional RF margin, 232 nodes per Home ID and four intermediate repeaters. No cross-network forwarding.

Proposed approach: precalculate candidate RF edges, build a bounded-hop layered graph per Home ID, use CP-SAT or branch-and-bound for candidate selection and assignment. Minimise total added equipment (or lexicographic controller/repeater counts); require all requested endpoints reachable. Optional single-repeater failure tolerance adds a separate feasibility constraint. Report proven optimum within finite candidates vs best feasible/time limit; never label a heuristic a global optimum. Validate against exhaustive small graphs (zero, one, multiple repeaters; two networks; impossible topology). No purchasing cost objective.
