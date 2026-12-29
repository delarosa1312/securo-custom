-- Review of upstream's refund rule before the v0.28.0 upgrade (#172, D-053). READ ONLY: run on the old release
-- (v0.23.0-custom.*, migration 135) as DEPLOY.md says. It prints, per workspace:
--   1. every category the upgrade marks as income, and why (migrations 169 and 170). A wrong one is turned off, and
--      a missing one turned on, in Categories after the upgrade.
--   2. the past months whose figures change: money back that was income and now lowers that category's spending.
-- Shared rows count whole here; on screen they count at your share.
begin read only;
\echo '1. Categories the upgrade marks as income'
with parts as (  -- each categorised row once, a split row through its lines
  select t.category_id, t.type, coalesce(t.amount_primary, t.amount) as amount, t.status,
         coalesce(t.reporting_date_override, t.effective_bill_date, case when exists (select 1 from app_settings
           where key = 'credit_card_accounting_mode' and value = 'accrual') then t.effective_date else t.date end) as month_of,
         (t.transfer_pair_id is null and not t.is_ignored and not t.exclude_from_pnl
          and not (t.source = 'settlement' and t.type = 'debit')) as counts, t.source
  from transactions t where t.category_id is not null and not t.has_category_lines
  union all
  select l.category_id, t.type, coalesce(l.amount * t.amount_primary / nullif(t.amount, 0), l.amount), t.status,
         coalesce(t.reporting_date_override, t.effective_bill_date, case when exists (select 1 from app_settings
           where key = 'credit_card_accounting_mode' and value = 'accrual') then t.effective_date else t.date end),
         (t.transfer_pair_id is null and not t.is_ignored and not t.exclude_from_pnl
          and not (t.source = 'settlement' and t.type = 'debit')), t.source
  from transaction_category_lines l join transactions t on t.id = l.transaction_id
), sums as (
  select category_id, count(*) filter (where type = 'credit') as credits, count(*) filter (where type = 'debit') as debits,
         sum(case when not counts then 0 when type = 'credit' then abs(amount) else -abs(amount) end) as net
  from parts where type in ('credit', 'debit') group by category_id
), marked as (
  select c.id, c.workspace_id, c.name, c.treat_as_transfer or c.is_ignored as outside, s.credits, s.debits, s.net,
         case
           when c.name in ('Fizetés és bevételek','Gehalt & Einnahmen','Mzda a príjmy','Mzda a příjmy',
             'Salaire & Revenus','Salario e Ingresos','Salaris & Inkomen','Salary & Income','Salário & Renda',
             'Salário & Rendimentos','Stipendio e Entrate','Wynagrodzenie i Przychody','Μισθός & Εισοδήματα',
             'Зарплата и доходы','Зарплата та доходи','משכורת והכנסות','वेतन और आय','給与・収入','薪资收入','薪金及收入')
             then 'default salary category'
           when g.name in ('Bevételek','Einkommen','Entrate','Income','Ingresos','Inkomen','Przychody','Príjmy',
             'Příjmy','Renda','Rendimentos','Revenus','Εισόδημα','Доходи','Доходы','הכנסות','आय','収入','收入')
             then 'in the income group'
           when s.credits > 0 and s.debits = 0 then 'only credits (check: refunds only?)'
           when s.net > 0 then 'credits outweigh debits (check: a large refund?)'
         end as why
  from categories c left join category_groups g on g.id = c.group_id left join sums s on s.category_id = c.id
)
select w.name as workspace, m.name as category, m.why, coalesce(m.credits, 0) as credits, coalesce(m.debits, 0) as debits,
       round(coalesce(m.net, 0), 2) as net
from marked m join workspaces w on w.id = m.workspace_id where m.why is not null order by 1, 3, 2;
\echo '2. Past months that change'
with parts as (  -- each categorised row once, a split row through its lines
  select t.category_id, t.type, coalesce(t.amount_primary, t.amount) as amount, t.status,
         coalesce(t.reporting_date_override, t.effective_bill_date, case when exists (select 1 from app_settings
           where key = 'credit_card_accounting_mode' and value = 'accrual') then t.effective_date else t.date end) as month_of,
         (t.transfer_pair_id is null and not t.is_ignored and not t.exclude_from_pnl
          and not (t.source = 'settlement' and t.type = 'debit')) as counts, t.source
  from transactions t where t.category_id is not null and not t.has_category_lines
  union all
  select l.category_id, t.type, coalesce(l.amount * t.amount_primary / nullif(t.amount, 0), l.amount), t.status,
         coalesce(t.reporting_date_override, t.effective_bill_date, case when exists (select 1 from app_settings
           where key = 'credit_card_accounting_mode' and value = 'accrual') then t.effective_date else t.date end),
         (t.transfer_pair_id is null and not t.is_ignored and not t.exclude_from_pnl
          and not (t.source = 'settlement' and t.type = 'debit')), t.source
  from transaction_category_lines l join transactions t on t.id = l.transaction_id
), sums as (
  select category_id, count(*) filter (where type = 'credit') as credits, count(*) filter (where type = 'debit') as debits,
         sum(case when not counts then 0 when type = 'credit' then abs(amount) else -abs(amount) end) as net
  from parts where type in ('credit', 'debit') group by category_id
), marked as (
  select c.id, c.workspace_id, c.name, c.treat_as_transfer or c.is_ignored as outside, s.credits, s.debits, s.net,
         case
           when c.name in ('Fizetés és bevételek','Gehalt & Einnahmen','Mzda a príjmy','Mzda a příjmy',
             'Salaire & Revenus','Salario e Ingresos','Salaris & Inkomen','Salary & Income','Salário & Renda',
             'Salário & Rendimentos','Stipendio e Entrate','Wynagrodzenie i Przychody','Μισθός & Εισοδήματα',
             'Зарплата и доходы','Зарплата та доходи','משכורת והכנסות','वेतन और आय','給与・収入','薪资收入','薪金及收入')
             then 'default salary category'
           when g.name in ('Bevételek','Einkommen','Entrate','Income','Ingresos','Inkomen','Przychody','Príjmy',
             'Příjmy','Renda','Rendimentos','Revenus','Εισόδημα','Доходи','Доходы','הכנסות','आय','収入','收入')
             then 'in the income group'
           when s.credits > 0 and s.debits = 0 then 'only credits (check: refunds only?)'
           when s.net > 0 then 'credits outweigh debits (check: a large refund?)'
         end as why
  from categories c left join category_groups g on g.id = c.group_id left join sums s on s.category_id = c.id
)
select w.name as workspace, to_char(p.month_of, 'YYYY-MM') as month, m.name as category,
       round(sum(abs(p.amount)), 2) as income_and_expenses_both_lower_by
from parts p join marked m on m.id = p.category_id join workspaces w on w.id = m.workspace_id
where m.why is null and not m.outside and p.type = 'credit' and p.counts and p.status = 'posted'
  and p.source <> 'opening_balance' and p.month_of <= current_date
group by 1, 2, 3 order by 1, 2, 3;
rollback;
