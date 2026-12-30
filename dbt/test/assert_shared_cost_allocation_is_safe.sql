select *
from {{ ref('fct_daily_shared_cost_allocation') }}
where (daily_active_users = 0 and (
          allocated_shared_cost != 0
          or shared_cost_per_active_user != 0
      ))
   or (total_active_users = 0 and (
          allocation_pct != 0
          or allocated_shared_cost != 0
          or unallocated_shared_cost != total_shared_cost
      ))
   or allocation_pct < 0
   or allocation_pct > 1
   or (daily_active_users > 0 and total_active_users > 0 and (
          abs(allocation_pct - daily_active_users::double / total_active_users) > 0.000000000001
          or abs(allocated_shared_cost - total_shared_cost * allocation_pct) > 0.00000001
          or abs(shared_cost_per_active_user
                  - allocated_shared_cost / daily_active_users) > 0.000000000001
      ))
   or shared_cost_per_active_user is null
