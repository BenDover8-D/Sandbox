// Единственное место, которое знает про оплату.
// Сейчас это ТЕСТ: деньги не списываются, доступ хранится на устройстве.
//
// Для настоящей СБП: start() должен запросить у СВОЕГО сервера создание платежа
// и открыть ссылку эквайера, а active() - спрашивать сервер. Флагу в localStorage
// верить нельзя: его легко подделать. Ключи эквайера в этот код не класть.
import { state, save } from './store.js';

export const PLANS = [
  { id: 'year', price: 1490, name: 'Год', hint: 'около 124 ₽ в месяц', days: 365 },
  { id: 'month', price: 199, name: 'Месяц', hint: 'можно отменить', days: 30 },
];
export const TEST = true;
export const active = () => !!state.pro && state.pro.until > Date.now();
export async function start(planId) {
  const plan = PLANS.find(p => p.id === planId);
  state.pro = { plan: plan.id, until: Date.now() + plan.days * 864e5, test: true };
  save();
}
export async function cancel() { state.pro = null; save(); }
