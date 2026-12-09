const app = document.getElementById('app');
const S = { view: 'welcome', me: null, avatar: null, stack: [], k: 'expense', plan: 'budgets', filter: 'all', txStatus: '', q: '', txFrom: '', txTo: '', txMember: '', txCategory: '', txWallet: '', memberMonth: new Date().getMonth()+1, memberYear: new Date().getFullYear(), rows: [], bills: [], budgets: [], goals: [], wallets: null, wd: null, wk: null, w: null, wid: null, id: null, invite: null, inviteInfo: null, reset: null, resetSent: null, reportMonth: new Date().getMonth()+1, reportYear: new Date().getFullYear(), reportPeriod:'month', reportFrom:'', reportTo:'', checkoutPeriod: 'monthly', checkoutAction: 'purchase', paymentId: null, paymentResult: null, paymentReceiptId: null, paymentSubscriptionId: null };

/* ---------- Formatting helpers ---------- */
const peso = n => { const a = Math.abs(Number(n) || 0); return (n < 0 ? '−' : '') + '₱' + a.toLocaleString('en-PH', { minimumFractionDigits: a % 1 ? 2 : 0, maximumFractionDigits: 2 }); };
const kpeso = n => { const a = Math.abs(n); return (n < 0 ? '−' : '') + '₱' + (a >= 1e6 ? +(a / 1e6).toFixed(1) + 'M' : a >= 1e3 ? +(a / 1e3).toFixed(1) + 'k' : Math.round(a)); };
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const iso = d => new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
const today = () => iso(new Date());
const days = d => Math.round((new Date(d + 'T00:00') - new Date(today() + 'T00:00')) / 864e5);
const fdate = (d, o = { month: 'short', day: 'numeric' }) => new Date(d + 'T00:00').toLocaleDateString('en-PH', o);
const lbl = d => { const n = days(d); return n === 0 ? 'Today' : n === -1 ? 'Yesterday' : fdate(d, { weekday: 'short', month: 'short', day: 'numeric' }); };
const due = d => { const n = days(d); return n < 0 ? [`Overdue by ${-n} day${n === -1 ? '' : 's'}`, 'bad'] : n === 0 ? ['Due today', 'warn'] : n <= 3 ? [`Due in ${n} day${n === 1 ? '' : 's'}`, 'warn'] : [`Due ${fdate(d)}`, '']; };
const first = n => String(n || '').trim().split(/\s+/)[0];
const owner = () => !!S.me?.family?.owner;
const manageFinances = () => !!S.me?.family?.permissions?.manage_finances || owner() || S.me?.family?.role === 'Parent';
const isPrem = () => S.me?.family?.plan === 'premium';
const approved = t => !t.status || t.status === 'approved';
const sum = (l, f) => l.reduce((a, x) => a + f(x), 0);
const hue = s => [...String(s)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);

/* ---------- Icons (24px stroke) ---------- */
const ic = p => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${p}</svg>`;
const I = {
  home: ic('<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>'),
  list: ic('<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>'),
  plan: ic('<rect x="3" y="4" width="18" height="17" rx="3"/><path d="M16 2v4M8 2v4M3 10h18M8.5 15.5l2.5 2.5 4.5-4.5"/>'),
  users: ic('<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0M16 4a4 4 0 0 1 0 8M22 21a7 7 0 0 0-4-6.3"/>'),
  chart: ic('<path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 6-6"/>'),
  plus: ic('<path d="M12 5v14M5 12h14"/>'),
  back: ic('<path d="m15 18-6-6 6-6"/>'),
  next: ic('<path d="m9 18 6-6-6-6"/>'),
  up: ic('<path d="M7 17 17 7M8 7h9v9"/>'),
  down: ic('<path d="M17 7 7 17M16 17H7V8"/>'),
  receipt: ic('<path d="M5 3h14v18l-3-2-2 2-2-2-2 2-2-2-3 2z"/><path d="M9 8h6M9 12h6"/>'),
  target: ic('<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>'),
  trash: ic('<path d="M3 6h18M8 6V4h8v2M19 6l-1 14a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1L5 6"/>'),
  edit: ic('<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>'),
  copy: ic('<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>'),
  x: ic('<path d="M18 6 6 18M6 6l12 12"/>'),
  check: ic('<path d="M20 6 9 17l-5-5"/>'),
  dl: ic('<path d="M12 3v12m-5-5 5 5 5-5M4 21h16"/>'),
  crown: ic('<path d="m3 7 4.5 4L12 4l4.5 7L21 7l-2 12H5z"/>'),
  logout: ic('<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>'),
  eye: ic('<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'),
  eyeOff: ic('<path d="M3 3l18 18M10.6 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6A17 17 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6M9.9 9.9a3 3 0 0 0 4.2 4.2"/>'),
  search: ic('<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>'),
  brief: ic('<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18"/>'),
  send: ic('<path d="M22 2 11 13M22 2l-7 20-4-9-9-4z"/>'),
  refresh: ic('<path d="M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5"/>'),
  camera: ic('<path d="M3 8a2 2 0 0 1 2-2h2l2-3h6l2 3h2a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><circle cx="12" cy="13" r="4"/>'),
  mail: ic('<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>'),
  wallet: ic('<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>'),
  card: ic('<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M2 10h20M6 15h4"/>'),
  share: ic('<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.6 13.5 6.8 4M15.4 6.5l-6.8 4"/>'),
};

/* ---------- Categories ---------- */
const CATS = { expense: ['Food', 'Groceries', 'Bills', 'Transport', 'Tuition', 'Health', 'Shopping', 'Other'], income: ['Salary', 'Allowance', 'Business', 'Gift', 'Other'] };
const EMO = { Food: '🍲', Groceries: '🛒', Bills: '💡', Transport: '🚌', Tuition: '🎓', Health: '💊', Shopping: '🛍️', Salary: '💼', Allowance: '👛', Business: '🏪', Gift: '🎁', Other: '📦' };
const HUE = { Food: 24, Groceries: 140, Bills: 45, Transport: 210, Tuition: 265, Health: 340, Shopping: 300, Salary: 160, Allowance: 190, Business: 100, Gift: 0, Other: 220 };
const ch = c => HUE[c] ?? hue(c);
const catIco = c => `<span class="cat" style="--h:${ch(c)}">${EMO[c] || '🏷️'}</span>`;

/* ---------- Wallets (Cash Wallet & Card Wallet) ---------- */
const wIco = w => ({ cash: '💵', bank: '🏦', ewallet: '📱', card: '💳' }[w.kind] || '👛');
const isCredit = w => w.kind === 'card' && w.card_type === 'credit';
const wHue = w => w.kind === 'cash' ? 155 : hue(w.bank || w.name);
const wSub = w => w.kind === 'cash' ? 'Cash on hand' : w.kind === 'bank' ? `Bank account${w.bank ? ` · ${esc(w.bank)}` : ''}` : w.kind === 'ewallet' ? `E-wallet${w.bank ? ` · ${esc(w.bank)}` : ''}` : `${esc(w.bank || (isCredit(w) ? 'Credit card' : 'Debit card'))} · ${isCredit(w) ? 'Credit' : 'Debit'} •••• ${esc(w.last4)}`;
// The coloured card face. With link=true it is a button that opens the wallet.
const wFace = (w, link) => {
  const credit = isCredit(w), tag = link ? 'button' : 'div', over = !credit && w.balance < 0;
  const pct = credit && w.credit_limit ? w.owed / w.credit_limit * 100 : 0;
  return `<${tag} class="wcard" style="--h:${wHue(w)}" ${link ? `data-go="wallet" data-wid="${w.id}"` : ''}>
    <span class="wtop"><span class="wname">${wIco(w)} ${esc(w.name)}</span>${over ? '<span class="wtag bad">Overdrawn</span>' : `<span class="wtag">${({cash:'Cash',bank:'Bank',ewallet:'E-wallet',card:credit ? 'Credit' : 'Debit'})[w.kind] || 'Wallet'}</span>`}</span>
    <span><small>${credit ? 'Amount owed' : 'Balance'}</small><span class="wbal">${credit ? peso(w.owed) : peso(w.balance)}</span></span>
    ${credit && w.credit_limit ? `<span class="wutil">${bar(pct)}<small>${peso(w.available)} available of ${peso(w.credit_limit)}</small></span>` : ''}
    <span class="wbot"><span>${w.kind === 'card' ? `•••• •••• •••• ${esc(w.last4)}` : esc(w.description || wSub(w))}</span><span>${w.kind === 'card' ? esc(w.bank || '') : ''}</span></span></${tag}>`;
};
// Compact row for the Home screen.
const wRow = w => `<button class="item" data-go="wallet" data-wid="${w.id}"><span class="cat" style="--h:${wHue(w)}">${wIco(w)}</span><span class="grow"><b>${esc(w.name)}</b><small>${wSub(w)}</small></span><span class="amt ${w.balance < 0 ? 'tx-out' : ''}">${peso(w.balance)}</span></button>`;
const walletChips = (ws, sel) => ws.length ? `<fieldset class="field"><legend>Wallet</legend><div class="chips"><label class="chip"><input type="radio" name="wallet_id" value="" ${sel ? '' : 'checked'}>No wallet</label>${ws.map(w => `<label class="chip"><input type="radio" name="wallet_id" value="${w.id}" ${String(sel) === String(w.id) ? 'checked' : ''}>${wIco(w)} ${esc(w.name)}${w.kind === 'card' ? ` ••${esc(w.last4)}` : ''}</label>`).join('')}</div></fieldset>` : '';

/* ---------- Small components ---------- */
const logo = '<span class="wordmark"><img src="/logo.svg" alt="" width="38" height="38">Gastos</span>';
const bar = (p, cls = '', color = '') => `<span class="bar ${cls}"><i style="width:${Math.min(100, Math.max(0, p))}%;${color ? `background:${color}` : ''}"></i></span>`;
const empty = (art, title, text, cta = '') => `<div class="empty"><div class="art">${art}</div><b>${title}</b><p>${text}</p>${cta}</div>`;
const cardH = (title, more = '') => `<div class="card-h"><h3>${title}</h3>${more}</div>`;
const field = (label, input, hint = '') => `<label class="field"><span>${label}</span>${input}${hint ? `<small>${hint}</small>` : ''}</label>`;
const pw = (name, ph, extra = '') => `<div class="pw"><input name="${name}" type="password" placeholder="${ph}" ${extra}><button type="button" class="link peek" data-act="peek" aria-label="Show password">Show</button></div>`;
const money = (name, v = '', extra = '') => `<input name="${name}" type="number" inputmode="decimal" step="0.01" min="0.01" placeholder="₱ 0.00" value="${v}" required ${extra}>`;
const stat = (label, value, cls = '') => `<div class="stat"><small>${label}</small><b class="${cls}">${value}</b></div>`;
const av = (name, img, cls = '') => img ? `<img class="av ${cls}" src="${esc(img)}" alt="">` : `<span class="av ${cls}" style="--h:${hue(name)}">${esc(String(name || '?').trim().split(/\s+/).map(w => w[0]).slice(0, 2).join('').toUpperCase())}</span>`;
const meBtn = () => `<button class="me-btn" data-go="profile" aria-label="Your profile">${av(S.me.name, S.avatar, 'sm')}</button>`;
const seg = (items, cur, attr) => `<div class="seg">${items.map(([k, l]) => `<button ${attr(k)} class="${cur === k ? 'on' : ''}">${l}</button>`).join('')}</div>`;
const lock = (title, sub) => `<button class="promo" data-go="premium"><span class="crown">${I.crown}</span><span class="grow"><b>${title}</b><small>${sub}</small></span>${I.next}</button>`;

let tt;
function toast(m, err) { const t = document.getElementById('toast'); t.textContent = m; t.className = 'on' + (err ? ' err' : ''); clearTimeout(tt); tt = setTimeout(() => t.className = '', 3400); }

function sheet(html, onClose) {
  closeSheet();
  const s = document.createElement('div');
  s.className = 'scrim'; s.onClose = onClose;
  s.innerHTML = `<div class="sheet" role="dialog" aria-modal="true"><span class="grab"></span>${html}</div>`;
  s.addEventListener('click', e => { if (e.target === s || e.target.closest('[data-close]')) closeSheet(); });
  document.body.append(s);
  requestAnimationFrame(() => s.classList.add('on'));
  setTimeout(() => s.querySelector('input:not([type=hidden]),select,[data-ok]')?.focus(), 60);
  return s;
}
function closeSheet() { document.querySelectorAll('.scrim').forEach(s => { s.remove(); s.onClose?.(); }); }
function syncKindPanels(form, kind) {
  form.querySelectorAll('[data-kind-panel]').forEach(panel => {
    const active=panel.dataset.kindPanel===kind;
    panel.hidden=!active;
    panel.querySelectorAll('input,select,button').forEach(control=>control.disabled=!active);
  });
  const wallet=form.querySelector('[data-income-wallet]'), inline=form.querySelector('[data-inline-wallet]');
  if(wallet){wallet.required=kind==='income';const creating=kind==='income'&&wallet.value==='new';if(inline){inline.hidden=!creating;inline.querySelectorAll('input,select').forEach(control=>{control.disabled=!creating;control.required=creating&&control.hasAttribute('data-inline-wallet-required');});}}
}
function syncWalletFunding(form, source) {
  const amount=form.querySelector('[data-wallet-amount]');
  if(amount){amount.required=source!=='existing';amount.min=source==='existing'?'0':'0.01';}
  form.querySelectorAll('[data-funding-group]').forEach(group=>{
    const active=group.dataset.fundingGroup===source;group.hidden=!active;
    group.querySelectorAll('input,select').forEach(control=>{control.disabled=!active;control.required=active&&control.hasAttribute('data-funding-required');});
  });
}
function syncWalletCardType(form, kind) {
  const credit=kind==='credit',selector=form.querySelector('[data-wallet-funding]');
  const sourceField=selector?.closest('.field'),amountLabel=form.querySelector('#ballbl');
  if(sourceField){sourceField.hidden=credit;selector.disabled=credit;}
  form.querySelectorAll('[data-funding-group]').forEach(group=>{
    if(credit){group.hidden=true;group.querySelectorAll('input,select').forEach(control=>control.disabled=true);}
  });
  if(amountLabel)amountLabel.textContent=credit?'Amount owed now':'Starting amount';
  if(!credit&&selector)syncWalletFunding(form,selector.value||'existing');
}
const ask = (title, msg, ok = 'Confirm', danger) => new Promise(res => {
  const s = sheet(`<h3>${title}</h3><p class="mu">${msg}</p><div class="actions"><button class="btn ghost" data-close>Cancel</button><button class="btn ${danger ? 'danger' : ''}" data-ok>${ok}</button></div>`, () => res(false));
  s.querySelector('[data-ok]').onclick = () => { res(true); closeSheet(); };
});

async function api(p, m = 'GET', b) {
  const r = await fetch('/api/' + p, { method: m, headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + (localStorage.t || '') }, body: b ? JSON.stringify(b) : undefined });
  if (p === 'export' && r.ok) return r.blob();
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && p !== 'signin') { localStorage.removeItem('t'); S.me = null; S.view = 'welcome'; }
  if (!r.ok) throw new Error(d.error || 'Something went wrong');
  return d;
}

/* ---------- Shared list rows ---------- */
const statusBadge = t => t.status === 'pending' ? ' <span class="badge warn">Pending approval</span>' : t.status === 'rejected' ? ' <span class="badge bad">Rejected</span>' : '';
const txRow = t => { const tag = t.id && t.can_edit ? 'button' : 'div'; return `<${tag} class="item tx ${approved(t) ? 'tx-' + t.kind : 'tx-pending'}" ${tag === 'button' ? `data-go="edittx" data-id="${t.id}"` : ''}>${catIco(t.category)}<span class="grow"><b>${esc(t.note || t.category)}</b><small><span class="cchip" style="--h:${ch(t.category)}">${esc(t.category)}</span> ${esc(t.member)}${t.wallet ? ` · ${esc(t.wallet)}` : ''}${t.id ? '' : ` · ${lbl(t.date)}`}${t.has_receipt ? ' · 🧾' : ''}${statusBadge(t)}</small></span><span class="amt ${approved(t) ? t.kind : 'mu'}">${t.kind === 'income' ? '+' : '−'}${peso(t.amount)}</span></${tag}>`; };
const approvalRow = t => `<div class="item">${catIco(t.category)}<span class="grow"><b>${esc(t.note || t.category)}</b><small>${esc(t.member)} · ${lbl(t.date)}</small></span><span class="end"><span class="amt">−${peso(t.amount)}</span><span class="row-acts">${t.has_receipt ? `<button class="iconbtn sm" data-act="receipt" data-id="${t.id}" aria-label="View receipt">🧾</button>` : ''}<button class="iconbtn sm" data-act="reject" data-id="${t.id}" aria-label="Reject ${esc(t.note || t.category)}">${I.x}</button><button class="btn sm soft" data-act="approve" data-id="${t.id}">${I.check}Approve</button></span></span></div>`;
const billRow = (b, full) => { const [t, c] = due(b.due); return `<div class="item">${catIco('Bills')}<span class="grow"><b>${esc(b.name)}</b><small><span class="badge ${c}">${t}</span></small></span><span class="end"><span class="amt">${peso(b.amount)}</span>${full && manageFinances() ? `<span class="row-acts"><button class="iconbtn sm" data-go="editbill" data-id="${b.id}" aria-label="Edit ${esc(b.name)}">${I.edit}</button><button class="btn sm soft" data-act="pay" data-id="${b.id}">${I.check}Paid</button></span>` : ''}</span></div>`; };
const budgetRow = b => {
  const lim = b.limit ?? b.monthly_limit, p = lim ? b.spent / lim * 100 : 0, cls = p >= 100 ? 'over' : p >= 80 ? 'warn' : '';
  return `<span class="brow">${catIco(b.category)}<span class="grow"><span class="between"><b>${esc(b.category)}</b><span class="small ${cls ? 'tx-' + cls : 'mu'}">${peso(b.spent)} / ${peso(lim)}</span></span>${bar(p, cls)}<small>${p >= 100 ? `Over by ${peso(b.spent - lim)}` : `${peso(lim - b.spent)} left · ${Math.round(p)}% used`}</small></span></span>`;
};
const flowChart = ms => {
  const max = Math.max(1, ...ms.flatMap(m => [m.income, m.expense]));
  return `<div class="chart">${ms.map((m, i) => `<div class="col ${i === ms.length - 1 ? 'now' : ''}" title="${m.label}: income ${peso(m.income)}, expenses ${peso(m.expense)}"><div class="bars"><i class="in" style="height:${m.income / max * 100}%"></i><i class="ex" style="height:${m.expense / max * 100}%"></i></div><span>${m.label}</span></div>`).join('')}</div><div class="legend"><span><i class="in"></i>Income</span><span><i class="ex"></i>Expenses</span></div>`;
};
const catBreakdown = (totals, total) => {
  const l = Object.entries(totals || {}).sort((a, b) => b[1] - a[1]);
  return l.length ? `<div class="stack">${l.map(([k, v]) => `<div class="brow">${catIco(k)}<span class="grow"><span class="between"><b>${esc(k)}</b><span class="amt">${peso(v)}</span></span>${bar(v / total * 100, '', `hsl(${ch(k)} 60% 48%)`)}<small>${Math.round(v / total * 100)}% of spending</small></span></div>`).join('')}</div>` : '<p class="note">No expenses recorded this month yet.</p>';
};
const spendingDonut = (totals,total) => {
  const rows=Object.entries(totals||{}).filter(([,v])=>v>0).sort((a,b)=>b[1]-a[1]);
  if(!rows.length||!total)return '<p class="note">No expenses recorded in this period yet.</p>';
  let at=0;const stops=rows.map(([name,value])=>{const start=at;at+=value*100/total;return `hsl(${ch(name)} 60% 48%) ${start}% ${at}%`;}).join(',');
  return `<div class="spending-donut-layout"><div class="spending-donut" role="img" aria-label="Spending by category, total ${peso(total)}" style="--donut:conic-gradient(${stops})"><span><small>Total spent</small><b>${peso(total)}</b></span></div><div class="spending-donut-legend">${rows.slice(0,6).map(([name,value])=>`<div><i style="background:hsl(${ch(name)} 60% 48%)"></i><span>${esc(name)}</span><b>${Math.round(value*100/total)}%</b></div>`).join('')}</div></div>`;
};

/* ---------- Views ---------- */
const V = {};
const auth = (title, sub, body) => ({ bare: 1, title, html: `<section class="auth"><div class="auth-top"><button class="link" data-back>Back</button>${logo}</div><h1>${title}</h1><p class="mu">${sub}</p>${body}</section>` });

V.welcome = async () => ({ bare: 1, html: `<section class="welcome"><div class="welcome-shell"><header class="welcome-head">${logo}<nav class="welcome-nav" aria-label="Main navigation"><button type="button" data-scroll="features">Features</button><button type="button" data-scroll="how-it-works">How it works</button></nav><button class="welcome-nav-cta" data-go="signin">Sign in <span aria-hidden="true">→</span></button></header>
  <div class="welcome-grid"><div class="intro"><span class="eyebrow"><i></i> MADE FOR FILIPINO FAMILIES</span>
  <h1>Make room for<br><em>what matters.</em></h1>
  <p class="lead">A calmer way to handle family money. Keep track of spending, stay ahead of bills, and build savings together.</p>
  <div class="welcome-actions"><button class="btn lg" data-go="signup">Get started for free <span aria-hidden="true">→</span></button><button class="btn ghost lg" data-go="signin">I already have an account</button></div>
  <p class="welcome-proof"><span>✓</span> Free to start <span>·</span> Up to 4 family members <span>·</span> Private wallets, shared family view</p></div>
  <div class="welcome-art" aria-label="Gastos wallet and family spending preview"><div class="art-glow"></div><div class="art-spark spark-one">✦</div><div class="art-spark spark-two">✳</div>
    <div class="preview-card"><div class="preview-top"><span class="preview-mark">${logo}</span><span class="preview-dots">•••</span></div><small class="preview-label">FAMILY BALANCE</small><strong class="preview-balance">₱24,680<span>.50</span></strong><div class="preview-change"><span>↗</span> Your month, in view</div><div class="preview-rule"></div>
      <div class="preview-row"><span class="preview-icon mint">↗</span><span><b>Money in</b><small>Payday · Today</small></span><strong class="positive">+₱18,500</strong></div>
      <div class="preview-row"><span class="preview-icon peach">↘</span><span><b>Groceries</b><small>Logged by Alex · Yesterday</small></span><strong>−₱2,340</strong></div>
      <div class="preview-goal"><span class="goal-icon">⌂</span><span><small>FAMILY GOAL</small><b>Emergency fund</b></span><span class="goal-percent">68%</span><i><u></u></i></div>
    </div><div class="float-note"><span class="float-check">✓</span><span><b>Bill reminder</b><small>Electricity · Due in 2 days</small></span></div>
    <div class="art-caption"><span class="avatar-pile"><i>A</i><i>M</i><i>J</i></span><span>One family. A clearer picture.</span></div>
  </div></div><footer class="welcome-foot"><span>Simple money habits, built together.</span><span>Gastos <b>•</b> Your family’s money companion</span></footer></div>
  <div class="site-sections"><section class="site-features" id="features"><div class="section-heading"><span class="eyebrow"><i></i> LESS MONEY STRESS</span><h2>One family view.<br><em>More peace of mind.</em></h2><p>Small money moments are easier when everyone has a clear place to start.</p></div>
    <div class="feature-grid"><article class="feature-card"><span class="feature-icon green">↗</span><h3>Know where it goes</h3><p>Log income and expenses as they happen. See this month’s flow and recent activity without digging through chats.</p></article>
      <article class="feature-card"><span class="feature-icon gold">◷</span><h3>Stay ahead of bills</h3><p>Keep due dates in one shared view and mark bills paid when they’re handled. Fewer last-minute surprises.</p></article>
      <article class="feature-card"><span class="feature-icon lilac">✳</span><h3>Save with a reason</h3><p>Give a family goal a name, set a target, and watch contributions bring it closer—one step at a time.</p></article></div>
    </section><section class="site-how" id="how-it-works"><div class="how-copy"><span class="eyebrow"><i></i> EASY TO GET GOING</span><h2>Start simple.<br><em>Build together.</em></h2><p>No complicated setup. Create your space and add the pieces that matter to your family.</p><button class="btn" data-go="signup">Create your free account <span aria-hidden="true">→</span></button></div>
      <ol class="how-steps"><li><span>01</span><div><b>Create your family space</b><p>Choose a family name and invite the people you want to plan with.</p></div></li><li><span>02</span><div><b>Add your own wallets</b><p>Only you see your wallet balances. The family sees the transactions you log, so everyone shares one picture.</p></div></li><li><span>03</span><div><b>Make a plan that sticks</b><p>Keep bills, budgets, and savings goals together in one calm overview.</p></div></li></ol>
    </section><section class="site-cta"><div><span class="eyebrow">A BETTER MONEY ROUTINE STARTS HERE</span><h2>Make the next peso count.</h2><p>Bring your family’s money picture into focus, one small step at a time.</p></div><button class="btn lg" data-go="signup">Get started for free <span aria-hidden="true">→</span></button></section>
    <footer class="site-footer">${logo}<span>Made for families, with care. <b>© Gastos</b></span></footer></div></section>` });

V.signup = async () => {
  const inv = S.inviteInfo;
  return auth(inv ? `Join ${esc(inv.family)}` : 'Create your account', inv ? `Create an account with <b>${esc(inv.email)}</b> to accept your invitation.` : 'It takes less than a minute. No credit card needed.',
    `<form data-f="signup" class="stack">${inv ? `<input type="hidden" name="invite_token" value="${esc(S.invite)}">` : ''}
    ${field('Full name', '<input name="name" autocomplete="name" placeholder="Juan dela Cruz" maxlength="120" required>')}
    ${field('Email', `<input name="email" type="email" autocomplete="email" placeholder="you@example.com" ${inv ? `value="${esc(inv.email)}" readonly` : ''} required>`)}
    ${field('Password', pw('password', 'At least 8 characters', 'minlength="8" autocomplete="new-password" required'))}
    ${field('Confirm password', pw('password2', 'Repeat your password', 'minlength="8" autocomplete="new-password" required'))}
    <button class="btn lg">Create account</button><p class="foot">Already have an account? <button type="button" class="link" data-go="signin">Sign in</button></p></form>`);
};
V.signin = async () => auth('Welcome back', S.inviteInfo ? `Sign in as <b>${esc(S.inviteInfo.email)}</b> to accept your invitation.` : 'Sign in to see how your family is doing.',
  `<form data-f="signin" class="stack">${field('Email', `<input name="email" type="email" autocomplete="email" placeholder="you@example.com" value="${esc(S.inviteInfo?.email || '')}" required>`)}
  ${field('Password', pw('password', 'Your password', 'autocomplete="current-password" required'))}
  <button type="button" class="link forgot" data-go="forgot">Forgot password?</button>
  <button class="btn lg">Sign in</button><p class="foot">New to Gastos? <button type="button" class="link" data-go="signup">Create an account</button></p></form>`);
V.forgot = async () => S.resetSent
  ? auth('Check your inbox', 'If an account exists for that email, a reset link is on its way. The link expires in 15 minutes.', `<div class="card"><b>${esc(S.resetSent)}</b><p class="note">Didn't get it? Check spam, or try again in a minute.</p></div><button class="btn lg" data-act="toSignin">Back to sign in</button>`)
  : auth('Reset your password', "Enter your account email and we'll send you a link to choose a new password.", `<form data-f="forgot" class="stack">${field('Email', '<input name="email" type="email" autocomplete="email" placeholder="you@example.com" required>')}<button class="btn lg">Send reset link</button></form>`);
V.reset = async () => auth('Choose a new password', 'Use at least 8 characters. You will be signed out on other devices.',
  `<form data-f="reset" class="stack">${field('New password', pw('password', 'At least 8 characters', 'minlength="8" autocomplete="new-password" required'))}${field('Confirm password', pw('password2', 'Repeat your password', 'minlength="8" autocomplete="new-password" required'))}<button class="btn lg">Update password</button></form>`);
V.join = async () => {
  const i = S.inviteInfo, same = S.me && S.me.email.toLowerCase() === i.email.toLowerCase();
  return auth("You're invited 🎉", `${esc(i.inviter || 'A family member')} wants you to manage money together on Gastos.`,
    `<div class="card invite-card">${av(i.family)}<span class="grow"><b>${esc(i.family)}</b><small>Invitation for ${esc(i.email)}${i.expires ? ` · expires ${fdate(i.expires.slice(0, 10))}` : ''}</small></span></div>` +
    (same ? `<button class="btn lg" data-act="accept">Join ${esc(i.family)}</button>`
      : S.me ? `<p class="note">You're signed in as <b>${esc(S.me.email)}</b>. Sign out, then sign in or sign up with <b>${esc(i.email)}</b> to accept.</p><button class="btn ghost lg" data-act="signout">Sign out</button>`
        : `<div class="stack"><button class="btn lg" data-go="signup">Create an account</button><button class="btn ghost lg" data-go="signin">I already have an account</button></div>`));
};

V.family = async () => ({ title: 'Set up your family', sub: `Welcome, ${esc(first(S.me.name))}!`, narrow: 1, html: `<div class="card stack">${empty('🏡', 'Your shared money space', "Create a family to track income, bills and savings together. You'll be the owner and can invite others.")}
  <form data-f="family" class="stack">${field('Family name', '<input name="name" placeholder="e.g. Santos Family" maxlength="120" required>')}
  <fieldset class="field"><legend>Your role</legend><div class="seg"><label><input type="radio" name="role" value="Parent" checked><span>Parent</span></label><label><input type="radio" name="role" value="Member"><span>Member</span></label></div></fieldset>
  <button class="btn lg">Create family</button></form></div>
  <p class="note center">Joining someone else's family? Open the invitation link from your email.</p><button class="btn ghost" data-act="signout">${I.logout}Sign out</button>` });

const inviteForm = () => {
  const f = S.me.family, used = f.members.length + f.invites.filter(i => i.status === 'pending').length;
  return `<form data-f="invite" class="card stack">${cardH('Invite a family member', `<span class="badge ${used >= f.limit ? 'bad' : ''}">${used} / ${f.limit} seats</span>`)}<p class="note" style="margin-top:-8px">They'll get a link to join <b>${esc(f.name)}</b>. Links expire after 7 days.</p><input name="email" type="email" placeholder="family@example.com" aria-label="Member email" required><label class="field"><span>Assign role</span><select name="role" aria-label="Family role"><option value="Member">Member</option><option value="Parent">Parent</option></select></label><small class="note">Parents can manage bills, budgets, goals and expense approvals. Members can manage their own transactions and contribute to goals.</small><button class="btn">${I.send}Invite</button></form>`;
};
const memberList = () => {
  const f = S.me.family;
  return `<div class="card list">${f.members.map(m => { const role = m.role || 'Member'; const desc = m.owner ? 'Full access · manages family, plan & finances' : role === 'Parent' ? 'Can manage bills, budgets, goals & expense approvals' : 'Can view family finances, manage own transactions & contribute to goals'; return `<div class="item">${av(m.name)}<span class="grow"><b>${esc(m.name)}</b><small>${desc}</small></span><span class="row-acts">${manageFinances()||m.id===S.me.id?`<button class="iconbtn sm" data-go="memberfinancial" data-id="${m.id}" aria-label="View ${esc(m.name)} financial overview">${I.chart}</button>`:''}${m.owner ? '<span class="badge gold">Owner</span>' : owner() ? `<button class="iconbtn sm" data-act="setallocation" data-id="${m.id}" aria-label="Set budget for ${esc(m.name)}">${I.wallet}</button><select class="member-role" data-member-role data-id="${m.id}" data-current-role="${esc(role)}" aria-label="Role for ${esc(m.name)}"><option value="Member" ${role === 'Member' ? 'selected' : ''}>Member</option><option value="Parent" ${role === 'Parent' ? 'selected' : ''}>Parent</option></select><button class="iconbtn sm" data-act="removemember" data-id="${m.id}" aria-label="Remove ${esc(m.name)}">${I.x}</button>` : `<span class="badge">${esc(role)}</span>`}</span></div>`; }).join('')}</div>`;
};
const inviteList = () => {
  const l = S.me.family.invites.filter(i => i.status === 'pending' || i.status === 'expired');
  return l.length ? `<h3 class="sec">Invitations</h3><div class="card list">${l.map(i => `<div class="item"><span class="av" style="--h:${hue(i.email)}">${I.mail}</span><span class="grow"><b>${esc(i.email)}</b><small>${esc(i.role || 'Member')} · ${i.status === 'expired' ? '<span class="badge bad">Expired</span>' : `${i.expires ? `Expires ${fdate(i.expires.slice(0, 10))} · ` : ''}${i.delivery === 'sent' ? 'Email sent' : i.delivery === 'failed' ? 'Email failed, share the link' : 'Share the link'}`}</small></span>${owner() ? `<span class="row-acts">${i.link ? `<button class="iconbtn sm" data-act="copylink" data-id="${i.id}" title="Copy invite link" aria-label="Copy invite link">${I.copy}</button>` : ''}<button class="iconbtn sm" data-act="resend" data-id="${i.id}" title="Resend" aria-label="Resend invite">${I.refresh}</button><button class="iconbtn sm" data-act="revoke" data-id="${i.id}" title="Cancel invite" aria-label="Cancel invite">${I.x}</button></span>` : '<span class="badge warn">Pending</span>'}</div>`).join('')}</div>` : '';
};
V.invite = async () => ({ title: 'Invite your family', sub: 'Almost done', narrow: 1, html: `${inviteForm()}<h3 class="sec">Members</h3>${memberList()}${inviteList()}<button class="btn lg" data-act="finish">Continue to dashboard ${I.next}</button>` });

V.home = async () => {
  const params=new URLSearchParams();
  if(S.reportPeriod==='month_year'){params.set('period','month_year');params.set('month',S.reportMonth);params.set('year',S.reportYear);}
  else if(S.reportPeriod==='custom'){params.set('period','custom');params.set('start',S.reportFrom||today());params.set('end',S.reportTo||today());}
  else params.set('period',S.reportPeriod);
  const d = await api(`dashboard?${params}`), f = S.me.family, h = new Date().getHours();
  S.bills = d.bills;
  const selectedMonth=d.selected?.month ?? S.reportMonth, selectedYear=d.selected?.year ?? S.reportYear;
  const month = new Date(selectedYear,selectedMonth-1,1).toLocaleDateString('en-PH', { month: 'long' });
  const periodLabel=S.reportPeriod==='year'?`Year ${selectedYear}`:S.reportPeriod==='last_year'?`Year ${selectedYear}`:S.reportPeriod==='last_month'?`${month} ${selectedYear}`:S.reportPeriod==='custom'?`${fdate(d.selected.start)} – ${fdate(d.selected.end)}`:`${month} ${selectedYear}`;
  const monthlyBudget=(d.budgets||[]).reduce((total,b)=>total+(Number(b.limit)||0),0);
  const periodFilter=`<div class="period-filter card report-period"><label class="field"><span>Reporting period</span><select data-report-period><option value="month" ${S.reportPeriod==='month'?'selected':''}>This month</option><option value="last_month" ${S.reportPeriod==='last_month'?'selected':''}>Last month</option><option value="year" ${S.reportPeriod==='year'?'selected':''}>This year</option><option value="last_year" ${S.reportPeriod==='last_year'?'selected':''}>Last year</option><option value="month_year" ${S.reportPeriod==='month_year'?'selected':''}>Select month and year</option><option value="custom" ${S.reportPeriod==='custom'?'selected':''}>Custom date range</option></select></label>${S.reportPeriod==='month_year'?`<label class="field"><span>Month</span><select data-report-month>${['January','February','March','April','May','June','July','August','September','October','November','December'].map((m,i)=>`<option value="${i+1}" ${i+1===S.reportMonth?'selected':''}>${m}</option>`).join('')}</select></label><label class="field"><span>Year</span><select data-report-year>${Array.from({length:Math.max(1,S.reportYear-2019+1)},(_,i)=>S.reportYear-i).map(y=>`<option value="${y}" ${y===S.reportYear?'selected':''}>${y}</option>`).join('')}</select></label>`:''}${S.reportPeriod==='custom'?`<label class="field"><span>From</span><input type="date" data-report-from value="${S.reportFrom||today()}"></label><label class="field"><span>To</span><input type="date" data-report-to value="${S.reportTo||today()}"></label>`:''}<button class="link" data-act="resetreports">Current month</button></div>`;
  const o = n => `style="order:${n}"`, soon = isPrem() ? d.bills.filter(b => days(b.due) <= 3) : [];
  const reminders = soon.length ? `<div class="alert" ${o(0)} role="status"><b>⏰ Bill reminder${soon.length > 1 ? 's' : ''}</b>${soon.map(b => `<span>${esc(b.name)}: ${due(b.due)[0].toLowerCase()} · ${peso(b.amount)}</span>`).join('')}</div>` : '';
  const approvals = d.approvals.length ? `<div class="card" ${o(0)}>${cardH(`Waiting for your approval`, `<span class="badge warn">${d.approvals.length}</span>`)}<div class="list">${d.approvals.map(approvalRow).join('')}</div></div>` : '';
  const wl = d.wallets || [], walletCard = `<div class="card" ${o(3)}>${cardH('Wallets & Accounts', wl.length ? '<button class="link" data-go="wallets">See all</button>' : '')}${wl.length ? `<div class="list">${wl.map(wRow).join('')}</div>` : empty('👛', 'No wallets yet', 'Choose cash, a bank account, or an e-wallet to get started.', `<button class="btn sm" data-go="addwallet" data-wk="choose">${I.plus}Add your first wallet</button>`)}</div>`;
  return { title: `${h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'}, ${esc(first(S.me.name))}`, sub: esc(f.name), nav: 1, right: meBtn(), html: `${periodFilter}<div class="grid"><div class="col">${reminders}${approvals}
  <section class="hero finance-summary" ${o(1)}><div class="finance-balance"><small title="Current cash, bank, and e-wallet balances in your active wallets">Total available balance</small><div class="big">${peso(d.wallet_totals?.available||0)}</div></div><div class="finance-metrics"><div class="finance-metric"><small title="Your active wallet balance before the selected reporting period">Your beginning balance</small><b>${peso(d.wallet_period?.beginning_balance||0)}</b></div><div class="finance-metric income"><small title="Combined monthly limit across your family’s budgets">Monthly budget</small><b>${peso(monthlyBudget)}</b></div><div class="finance-metric expense"><small title="Approved family expense transactions dated within the selected period">Family expenses</small><b>${peso(d.expense)}</b></div><div class="finance-metric"><small title="Family income minus family expenses for the selected period">Family net cash flow</small><b>${peso(d.balance)}</b></div></div><div class="finance-reconcile"><span title="Historical net balance across your active wallets">Ending balance <b>${peso(d.wallet_period?.ending_balance||0)}</b></span>${d.wallet_period?.existing_funds_added>0?`<span title="Opening balances recorded on wallets created during the selected period">Existing funds added <b>${peso(d.wallet_period.existing_funds_added)}</b></span>`:''}</div>${!d.income?`<div class="finance-hint">No new family income recorded for this period. Your available balance can include existing wallet funds. <button class="link" data-go="addtx" data-k="income">${I.plus}Add income</button></div>`:''}</section>
  <div class="quick" ${o(2)}><button data-go="addwallet" data-wk="choose"><i>${I.wallet}</i>Add wallet</button><button data-go="addtx" data-k="expense"><i class="ex">${I.down}</i>Expense</button>${manageFinances() ? `<button data-go="addbill"><i>${I.receipt}</i>Add bill</button><button data-go="addgoal"><i>${I.target}</i>New goal</button>` : `<button data-tab="plan" data-plan="bills"><i>${I.receipt}</i>Bills</button><button data-tab="plan" data-plan="goals"><i>${I.target}</i>Goals</button>`}</div>
  <div class="card" ${o(5)}>${cardH('Recent activity', '<button class="link" data-tab="tx">See all</button>')}${d.recent.length ? `<div class="list">${d.recent.map(txRow).join('')}</div>` : empty('🧾', 'No transactions yet', 'Log your first income or expense to get started.', `<button class="btn sm" data-go="addtx" data-k="expense">${I.plus}Add transaction</button>`)}</div>
  <div class="card" ${o(6)}>${cardH(`${periodLabel} cash flow`, '<button class="link" data-tab="reports">Reports</button>')}${flowChart(d.months)}</div>
  </div><div class="col">
  ${walletCard}
  ${d.bills.length ? `<div class="card" ${o(3)}>${cardH('Upcoming bills', '<button class="link" data-tab="plan" data-plan="bills">See all</button>')}<div class="list">${d.bills.slice(0, 3).map(b => billRow(b)).join('')}</div></div>` : ''}
  ${d.budgets.length ? `<div class="card" ${o(4)}>${cardH(`${month} budgets`, '<button class="link" data-tab="plan" data-plan="budgets">Manage</button>')}<div class="stack">${d.budgets.slice(0, 4).map(budgetRow).join('')}</div></div>` : ''}
  <div class="card" ${o(7)}>${cardH('Spending by category')}${spendingDonut(d.category_totals, d.expense)}</div>
  ${d.wallet_distribution?.length?`<div class="card wallet-distribution">${cardH('Wallet balance distribution')}<div class="stack">${(()=>{const positive=d.wallet_distribution.filter(w=>w.balance>0),total=positive.reduce((a,w)=>a+w.balance,0);return positive.map(w=>`<div class="distribution-row"><span class="between"><b>${esc(w.name)}</b><span>${peso(w.balance)}</span></span><span class="bar" role="progressbar" aria-label="${esc(w.name)} balance distribution" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${total?Math.round(w.balance*100/total):0}"><i style="width:${total?Math.round(w.balance*100/total):0}%"></i></span></div>`).join('')||'<p class="note">No positive wallet balances to compare yet.</p>';})()}</div></div>`:''}
  <button class="card goal" style="order:8;text-align:left;width:100%" data-tab="plan" data-plan="goals"><span class="ring" style="--p:${d.savings.percent}"><span>${d.savings.percent}%</span></span><span class="grow"><b>Family savings</b><small>${d.savings.target ? `${peso(d.savings.saved)} of ${peso(d.savings.target)} saved` : 'Create a goal to start saving together'}</small></span>${I.next}</button>
  ${f.plan === 'free' && owner() ? `<button class="promo" ${o(9)} data-go="premium"><span class="crown">${I.crown}</span><span class="grow"><b>Upgrade to Premium</b><small>Up to 10 members and advanced reports</small></span>${I.next}</button>` : ''}
  </div></div>` };
};

V.tx = async () => {
  const params=new URLSearchParams(); if(S.txFrom)params.set('start',S.txFrom); if(S.txTo)params.set('end',S.txTo); if(S.txMember)params.set('member_id',S.txMember); if(S.txCategory)params.set('category',S.txCategory); if(S.txWallet)params.set('wallet_id',S.txWallet); if(S.txStatus)params.set('status',S.txStatus); if(S.filter!=='all')params.set('kind',S.filter);
  const requestState=JSON.stringify([S.txFrom,S.txTo,S.txMember,S.txCategory,S.txWallet,S.txStatus,S.filter]);
  const [rows, walletData]=await Promise.all([api(`transactions${params.size?'?'+params.toString():''}`),api('wallets')]);
  if(requestState!==JSON.stringify([S.txFrom,S.txTo,S.txMember,S.txCategory,S.txWallet,S.txStatus,S.filter]))return V.tx();
  S.rows=rows;
  const members=S.me?.family?.members||[], cats=[...new Set(S.rows.map(x=>x.category).filter(Boolean))].sort(), wallets=walletData.wallets;
  if(S.txCategory&&!cats.includes(S.txCategory))cats.push(S.txCategory);
  return { title: 'Activity', sub: 'Every family transaction', nav: 1, right: meBtn(), html: `<div class="stack"><label class="field" style="position:relative"><span class="sr" hidden>Search</span><span style="position:absolute;left:14px;top:14px;color:var(--faint)">${I.search}</span><input data-search placeholder="Search notes, categories, members or wallets" value="${esc(S.q)}" style="padding-left:44px" aria-label="Search transactions"></label>${seg([['all', 'All'], ['expense', 'Expenses'], ['income', 'Income']], S.filter, k => `data-filter="${k}"`)}<div class="period-filter card tx-filter"><label class="field"><span>From</span><input type="date" data-tx-from value="${S.txFrom}"></label><label class="field"><span>To</span><input type="date" data-tx-to value="${S.txTo}"></label><label class="field"><span>Family member</span><select data-tx-member><option value="">Everyone</option>${members.map(m=>`<option value="${m.id}" ${String(S.txMember)===String(m.id)?'selected':''}>${esc(m.name)}</option>`).join('')}</select></label><label class="field"><span>Category</span><select data-tx-category><option value="">All categories</option>${cats.map(c=>`<option ${S.txCategory===c?'selected':''}>${esc(c)}</option>`).join('')}</select></label><label class="field"><span>Wallet</span><select data-tx-wallet><option value="">All wallets</option><option value="none" ${S.txWallet==='none'?'selected':''}>No wallet</option>${wallets.map(w=>`<option value="${w.id}" ${String(S.txWallet)===String(w.id)?'selected':''}>${esc(w.name)}</option>`).join('')}</select></label><label class="field"><span>Status</span><select data-tx-status><option value="">All statuses</option><option value="approved" ${S.txStatus==='approved'?'selected':''}>Approved</option><option value="pending" ${S.txStatus==='pending'?'selected':''}>Pending</option><option value="rejected" ${S.txStatus==='rejected'?'selected':''}>Rejected</option></select></label><button class="link" data-act="cleartxfilters">Clear filters</button></div></div><div id="txlist" class="stack">${txList()}</div>` };
};
function txList() {
  const hasFilters = !!(S.q.trim() || S.filter!=='all' || S.txFrom || S.txTo || S.txMember || S.txCategory || S.txWallet || S.txStatus);
  if (!S.rows.length) return hasFilters ? empty('🔍', 'No matches', 'No transactions match these filters. Try changing or clearing a filter.') : empty('🧾', 'No transactions yet', 'Add your first income or expense to start seeing where your money goes.', `<button class="btn" data-go="addtx" data-k="expense">${I.plus}Add transaction</button>`);
  const q = S.q.trim().toLowerCase(), rows = S.rows.filter(t => (S.filter === 'all' || t.kind === S.filter) && (!S.txFrom||t.date>=S.txFrom) && (!S.txTo||t.date<=S.txTo) && (!S.txMember||String(t.responsible_id)===String(S.txMember)) && (!S.txCategory||t.category===S.txCategory) && (!S.txWallet||(S.txWallet==='none'?!t.wallet_id:String(t.wallet_id)===String(S.txWallet))) && (!S.txStatus||t.status===S.txStatus) && (!q || [t.note, t.category, t.member, t.wallet].join(' ').toLowerCase().includes(q)));
  if (!rows.length) return empty('🔍', 'No matches', 'Try a different search or filter.');
  const ok = rows.filter(approved), inc = sum(ok, t => t.kind === 'income' ? t.amount : 0), exp = sum(ok, t => t.kind === 'expense' ? t.amount : 0), groups = {};
  rows.forEach(t => (groups[t.date] ||= []).push(t));
  return `<div class="stats">${stat('Money in', peso(inc), 'tx-in')}${stat('Money out', peso(exp), 'tx-out')}${stat('Net', peso(inc - exp), inc - exp < 0 ? 'tx-out' : 'tx-in')}</div><div class="legend2"><span><i class="dot in"></i>Income</span><span><i class="dot out"></i>Expense</span><span><i class="dot pend"></i>Pending / rejected</span></div>` +
    Object.entries(groups).map(([d, l]) => { const n = sum(l.filter(approved), t => t.kind === 'income' ? t.amount : -t.amount); return `<div><div class="day"><span>${lbl(d)}</span><span class="${n > 0 ? 'tx-in' : n < 0 ? 'tx-out' : ''}">${n > 0 ? '+' : ''}${peso(n)}</span></div><div class="card list" style="margin-top:6px">${l.map(txRow).join('')}</div></div>`; }).join('') +
    (S.rows.length >= 100 ? '<p class="note center">Showing the 100 most recent transactions. Export the full history from Reports.</p>' : '');
}

const receiptInput = '<input type="file" accept="image/*" capture="environment" class="vh" data-receipt>';
const receiptBlock = url => url
  ? `<img class="rimg" src="${esc(url)}" alt="Receipt photo"><span class="row-acts"><label class="btn sm ghost">${I.camera}Retake${receiptInput}</label><button type="button" class="btn sm text-danger" data-act="rmreceipt">${I.trash}Remove</button></span>`
  : `<label class="btn ghost">${I.camera}Scan receipt${receiptInput}</label><small class="note">Gastos reads the total and fills in the amount.</small>`;
const catChips = (k, sel) => { const l = [...CATS[k]]; if (sel && !l.includes(sel)) l.push(sel); sel = sel || l[0]; return l.map(c => `<label class="chip"><input type="radio" name="category" value="${esc(c)}" ${c === sel ? 'checked' : ''}>${EMO[c] || '🏷️'} ${esc(c)}</label>`).join(''); };
const incomeWalletField = (ws, selected, active) => {
  const create = !ws.length && !selected;
  return `<div data-kind-panel="income" ${active?'':'hidden'}><fieldset class="field"><legend>Deposit into wallet</legend><select name="wallet_id" data-income-wallet ${active?'required':'disabled'}>${ws.map(w=>`<option value="${w.id}" ${String(w.id)===String(selected)?'selected':''}>${esc(w.name)} · ${peso(w.balance)}</option>`).join('')}<option value="new" ${create?'selected':''}>＋ Create a wallet</option></select><div class="stack" data-inline-wallet ${create?'':'hidden'}>${field('Wallet type','<select name="new_wallet_kind"><option value="cash">Cash on hand</option><option value="bank">Bank account</option><option value="ewallet">E-wallet</option></select>')}${field('Wallet name','<input name="new_wallet_name" maxlength="80" placeholder="e.g. Cash on hand" data-inline-wallet-required>')}${field('Bank or provider (optional)','<input name="new_wallet_bank" maxlength="80" placeholder="e.g. BDO, GCash">')}<small class="note">Your entered income amount will be deposited once into this new wallet.</small></div></fieldset></div>`;
};
const txForm = (t, ws = []) => {
  const k = t.kind || S.k;
  return `<form data-f="savetx" class="stack tx-form">${t.id ? `<input type="hidden" name="id" value="${t.id}">` : ''}
  <div class="seg">${[['expense', 'Expense'], ['income', 'Income']].map(([v, l]) => `<label><input type="radio" name="kind" value="${v}" ${k === v ? 'checked' : ''}><span>${l}</span></label>`).join('')}</div>
  <label class="amount"><span>₱</span><input name="amount" type="number" inputmode="decimal" step="0.01" min="0.01" placeholder="0" value="${t.amount ?? ''}" aria-label="Amount" required autofocus></label>
  <fieldset class="field"><legend>Category</legend><div class="chips" id="catchips">${catChips(k, t.category)}</div></fieldset>
  ${t.id && t.mine === false ? '' : `${incomeWalletField(ws, t.id ? t.wallet_id : S.w, k==='income')}<div data-kind-panel="expense" ${k==='expense'?'':'hidden'}>${walletChips(ws, t.id ? t.wallet_id : S.w)}</div>`}
  ${S.me?.family && manageFinances() ? field('Responsible family member',`<select name="responsible_id"><option value="${S.me.id}" ${String(t.responsible_id||S.me.id)===String(S.me.id)?'selected':''}>${esc(S.me.name)} (me)</option>${S.me.family.members.filter(m=>m.id!==S.me.id).map(m=>`<option value="${m.id}" ${String(t.responsible_id)===String(m.id)?'selected':''}>${esc(m.name)}</option>`).join('')}</select>`) : `<input type="hidden" name="responsible_id" value="${S.me.id}">`}
  <div class="two">${field('Date', `<input name="date" type="date" value="${t.date || today()}" required>`)}<div data-kind-panel="income" ${k==='income'?'':'hidden'}>${field('Income source',`<input name="source" maxlength="200" placeholder="e.g. Monthly salary, allowance, gift" value="${esc(t.source||'')}" data-kind-input>`)}</div><div data-kind-panel="expense" ${k==='expense'?'':'hidden'}>${field('Note',`<input name="note" maxlength="200" placeholder="What was this for?" value="${esc(t.note || '')}" data-kind-input>`)}</div></div>
  <div data-kind-panel="income" ${k==='income'?'':'hidden'}>${field('Note (optional)','<input name="note" maxlength="200" placeholder="Optional details" data-kind-input>')}</div>
  ${isPrem() ? `<div class="receipt" id="rcpt">${receiptBlock(t.receipt_data)}</div>` : lock('Scan receipts with Premium', 'Snap a photo and Gastos reads the total')}
  ${t.status === 'pending' ? '<p class="note">This expense is waiting for the family owner\'s approval.</p>' : t.status === 'rejected' ? '<p class="note">The family owner rejected this expense. Edit it to send it for approval again, or delete it.</p>' : ''}
  <button class="btn lg">${t.id ? 'Save changes' : 'Save transaction'}</button>${t.id ? `<button type="button" class="btn text-danger" data-act="deltx" data-id="${t.id}">${I.trash}Delete transaction</button>` : ''}</form>`;
};
V.addtx = async () => ({ title: 'New transaction', back: 1, narrow: 1, wide: 1, html: txForm({}, (await api('wallets')).wallets) });
V.edittx = async () => { const [t, w] = await Promise.all([api(`transactions/${S.id}`), api('wallets')]); return { title: 'Edit transaction', back: 1, narrow: 1, wide: 1, html: txForm(t, w.wallets) }; };

/* ---------- Wallets screens ---------- */
V.wallets = async () => {
  const { wallets: ws, totals: t } = await api('wallets'), m = true;
  const add = `<button class="btn ghost" data-go="addwallet" data-wk="choose">${I.plus}Add wallet</button>`;
  if (!ws.length) return { title: 'Wallets & Accounts', sub: 'Your money, organized', back: 1, narrow: 1, wide: 1, html: `<div class="card">${empty('👛', 'Choose your first wallet', 'Keep cash, bank accounts, and e-wallet balances together. These are manual records; never enter bank credentials.', `<button class="btn" data-go="addwallet" data-wk="choose">${I.plus}Add your first wallet</button>`)}</div>` };
  return { title: 'Wallets & Accounts', sub: 'Your money, organized', back: 1, narrow: 1, wide: 1, html: `<div class="wallets-layout"><section class="wallet-summary"><section class="hero"><small>Total available funds</small><div class="big">${peso(t.available)}</div><div class="split"><div class="pill"><i>${I.wallet}</i><span><small>Cash</small><b>${peso(t.cash)}</b></span></div><div class="pill"><i>${I.card}</i><span><small>Banks</small><b>${peso(t.bank || 0)}</b></span></div></div><div class="split"><div class="pill"><i>📱</i><span><small>E-wallets</small><b>${peso(t.ewallet || 0)}</b></span></div><div class="pill"><i>${I.card}</i><span><small>Credit owed</small><b>${peso(t.owed)}</b></span></div></div></section><p class="note">Wallet balances are private to your account.</p></section>
  <section class="wallet-list"><div class="wallets-toolbar"><p class="note">${ws.length} active wallet${ws.length === 1 ? '' : 's'}</p>${add}</div><div class="wallet-grid">${ws.map(w => wFace(w, 1)).join('')}</div></section></div>` };
};
V.wallet = async () => {
  const w = S.wd = await api(`wallets/${S.wid}`), m = true, credit = isCredit(w);
  return { title: esc(w.name), sub: wSub(w), back: 1, narrow: 1, html: `${wFace(w)}
  <div class="quick"><button data-go="addtx" data-k="income" data-w="${w.id}"><i>${I.up}</i>${credit ? 'Payment' : 'Add income'}</button><button data-go="addtx" data-k="expense" data-w="${w.id}"><i class="ex">${I.down}</i>Add expense</button>${m ? `<button data-go="transfer" data-wid="${w.id}"><i>${I.refresh}</i>Transfer</button><button data-act="walletadjust" data-id="${w.id}"><i>${I.refresh}</i>Adjust</button>${!credit&&w.opening_balance>0?`<button data-act="reclassifyopening" data-id="${w.id}"><i>${I.up}</i>Record as income</button>`:''}<button data-go="editwallet" data-wid="${w.id}"><i>${I.edit}</i>Edit</button>` : ''}</div>
  <div class="stats">${stat('In this month', peso(w.month_income), 'tx-in')}${stat('Out this month', peso(w.month_expense), 'tx-out')}${credit && w.credit_limit ? stat('Credit limit', peso(w.credit_limit)) : ''}</div>
  <div class="card">${cardH('Activity')}${w.transactions.length ? `<div class="list">${w.transactions.map(txRow).join('')}</div>` : empty('🧾', 'No activity yet', 'Choose this wallet when you log a transaction and it will show up here.')}</div>
  <div class="card">${cardH('Balance history')}<button class="link" data-act="adjusthistory" data-id="${w.id}">View adjustments</button>${w.reclassifications?.length?`<div class="list">${w.reclassifications.map(a=>`<div class="item"><span class="grow"><b>${esc(a.reason||'Opening balance reclassified')}</b><small>${fdate(a.date)} · ${a.status==='active'?'Recorded as income':'Correction reversed'}</small></span><span class="amt">${peso(a.amount)}</span></div>`).join('')}</div>`:''}</div>
  ${m ? `<button class="btn text-danger" data-act="delwallet" data-id="${w.id}">${I.trash}Archive wallet</button>` : ''}` };
};
const walletForm = (w, wallets = []) => {
  const kind = w.kind || S.wk, card = kind === 'card', institution = kind === 'bank' || kind === 'ewallet', credit = isCredit(w);
  return `<form data-f="savewallet" class="stack wallet-form">${w.id ? `<input type="hidden" name="id" value="${w.id}">` : ''}<input type="hidden" name="kind" value="${kind}">
  ${field(card ? 'Card nickname' : 'Wallet name', `<input name="name" maxlength="80" placeholder="${card ? 'e.g. Payroll card' : kind === 'bank' ? 'e.g. BDO Savings' : kind === 'ewallet' ? 'e.g. Daily GCash' : 'e.g. Cash on hand'}" value="${esc(w.name || '')}" required>`)}
  ${institution ? field(kind === 'bank' ? 'Bank name' : 'E-wallet provider', `<input name="bank" maxlength="80" placeholder="${kind === 'bank' ? 'e.g. BDO, BPI, Metrobank' : 'e.g. GCash, Maya'}" value="${esc(w.bank || '')}">`) : ''}
  ${field('Description (optional)', `<input name="description" maxlength="200" placeholder="What do you use this wallet for?" value="${esc(w.description || '')}">`)}
  ${card ? `${field('Bank or issuer', `<input name="bank" maxlength="80" placeholder="e.g. BDO, BPI" value="${esc(w.bank || '')}">`)}
  ${w.id ? '' : `<fieldset class="field"><legend>Card type</legend><div class="seg">${[['debit', 'Debit'], ['credit', 'Credit']].map(([v, l]) => `<label><input type="radio" name="card_type" value="${v}" ${v === 'debit' ? 'checked' : ''}><span>${l}</span></label>`).join('')}</div></fieldset>`}
  ${field('Last 4 digits', `<input name="last4" inputmode="numeric" pattern="[0-9]{4}" maxlength="4" autocomplete="off" placeholder="1234" value="${esc(w.last4 || '')}" required>`, 'Only the last 4 digits. Never enter the full card number, expiry or CVV.')}
  <div class="only-credit" ${credit ? '' : 'hidden'}>${field('Credit limit', `<input name="credit_limit" type="number" inputmode="decimal" step="0.01" min="0.01" placeholder="₱ 0.00" value="${w.credit_limit ?? ''}">`, 'Optional. Lets Gastos show your available credit.')}</div>` : ''}
  ${w.id ? '<p class="note">To correct the balance, open the wallet and tap Adjust.</p>' : card && credit ? `<label class="field"><span>Amount owed now</span><input name="opening_balance" type="number" inputmode="decimal" step="0.01" min="0" placeholder="₱ 0.00" value="0"></label>` : `<label class="field"><span id="ballbl">Starting amount</span><input name="opening_balance" type="number" inputmode="decimal" step="0.01" min="0" placeholder="₱ 0.00" value="0" data-wallet-amount></label><div class="field"><span>Where is this money coming from?</span><select name="funding_source" data-wallet-funding><option value="existing">Existing funds</option><option value="income">New income</option><option value="transfer" ${wallets.length?'':'disabled'}>Transfer from another wallet</option></select></div><div data-funding-group="existing"><small class="note">Already had this money before tracking it in Gastos. It won’t count as income.</small></div><div class="stack" data-funding-group="income" hidden>${field('Income category',`<select name="income_category">${CATS.income.map(c=>`<option>${esc(c)}</option>`).join('')}</select>`)}${field('Income source','<input name="income_source" maxlength="100" placeholder="e.g. ABC Company, freelance client" data-funding-required>')}${field('Date received',`<input name="income_date" type="date" value="${today()}" data-funding-required>`)}${S.me?.family ? field('Responsible family member',`<select name="responsible_id">${S.me.family.members.map(m=>`<option value="${m.id}" ${m.id===S.me.id?'selected':''}>${esc(m.name)}</option>`).join('')}</select>`) : ''}${field('Notes (optional)','<input name="income_note" maxlength="100" placeholder="Optional details">')}</div><div class="stack" data-funding-group="transfer" hidden>${field('Transfer from',`<select name="from_wallet_id" data-funding-required>${wallets.map(x=>`<option value="${x.id}">${esc(x.name)} · ${peso(x.balance)}</option>`).join('')}</select>`)}${field('Transfer date',`<input name="transfer_date" type="date" value="${today()}" data-funding-required>`)}</div>`}
  <button class="btn lg">${w.id ? 'Save changes' : card ? 'Add card' : 'Add wallet'}</button></form>`;
};
V.addwallet = async () => {
  if(S.wk === 'choose' || !S.wk) return { title: 'Add a wallet', sub: 'Choose a wallet type', back: 1, wide: 1, wallet: 1, html: `<div class="card list wallet-types">${[['cash','💵','Cash on Hand','Track money you keep in cash.'],['bank','🏦','Bank Account','Manually track a bank balance.'],['ewallet','📱','E-Wallet','Track GCash, Maya, or another provider.'],['card','💳','Debit or Credit Card','Track card spending and credit owed.']].map(([k,i,n,d])=>`<button class="item" data-go="addwallet" data-wk="${k}"><span class="cat">${i}</span><span class="grow"><b>${n}</b><small>${d}</small></span>${I.next}</button>`).join('')}</div><p class="note">No bank login, PIN, or full account number is needed.</p>` };
  const wallets=(await api('wallets')).wallets;
  return { title: `Add ${({cash:'Cash Wallet',bank:'Bank Account',ewallet:'E-Wallet',card:'Card'})[S.wk] || 'Wallet'}`, back: 1, wide: 1, wallet: 1, html: walletForm({}, wallets) };
};
V.editwallet = async () => ({ title: 'Edit wallet', back: 1, wide: 1, wallet: 1, html: walletForm(await api(`wallets/${S.wid}`)) });
V.transfer = async () => {
  const {wallets}=await api('wallets'), w=wallets.find(x=>String(x.id)===String(S.wid)), others=wallets.filter(x=>x.id!==w?.id);
  if(!w||!others.length)return {title:'Transfer money',back:1,narrow:1,html:`<div class="card">${empty('↔️','Add another wallet','Transfers move money between your own active wallets.')}</div>`};
  return {title:'Transfer money',sub:'Move funds between your wallets',back:1,narrow:1,html:`<form data-f="transfer" class="card stack"><input type="hidden" name="from_wallet_id" value="${w.id}"><input type="hidden" name="request_key" value="${crypto.randomUUID()}">${field('From wallet',`<input value="${esc(w.name)} · ${peso(w.balance)}" readonly>`)}${field('To wallet',`<select name="to_wallet_id" required>${others.map(x=>`<option value="${x.id}">${esc(x.name)} · ${peso(x.balance)}</option>`).join('')}</select>`)}${field('Amount',money('amount',''))}${field('Transfer fee (optional)',`<input name="fee" type="number" min="0" step="0.01" value="0">`)}${field('Date',`<input type="date" name="date" value="${today()}" required>`)}${field('Note (optional)','<input name="note" maxlength="200">')}<p class="note">Transfers don’t count as income or spending. Any fee is recorded as an expense.</p><button class="btn lg">Transfer money</button></form>`};
};

const P = {};
V.plan = async () => ({ title: 'Plan', sub: 'Wallets, bills, budgets & goals', nav: 1, right: meBtn(), html: seg([['budgets', 'Budgets'], ['bills', 'Bills'], ['goals', 'Goals']], S.plan, k => `data-tab="plan" data-plan="${k}"`) + await P[S.plan]() });
P.budgets = async () => {
  const b = S.budgets = await api('budgets'), full = !isPrem() && b.length >= 3;
  const add = !manageFinances() ? '' : full ? lock('Unlimited budgets with Premium', 'The Free plan includes 3 budgets') : `<button class="btn ${b.length ? 'ghost' : ''}" data-act="budget">${I.plus}Set a budget</button>`;
  if (!b.length) return `<div class="card">${empty('🧮', 'No budgets yet', manageFinances() ? 'Set a monthly limit per category and Gastos will warn you when you get close.' : "Your family Parent or owner hasn't set any budgets yet.", add)}</div>`;
  const lim = sum(b, x => x.monthly_limit), sp = sum(b, x => x.spent);
  return `<div class="card stack"><div class="between"><span><small class="mu">Spent this month</small><h2>${peso(sp)}</h2></span><span class="mu small">of ${peso(lim)}</span></div>${bar(sp / lim * 100, sp >= lim ? 'over' : sp >= lim * .8 ? 'warn' : '')}</div>
  <div class="card list">${b.map(x => manageFinances() ? `<button class="item" data-act="budget" data-id="${x.id}">${budgetRow(x)}</button>` : `<div class="item">${budgetRow(x)}</div>`).join('')}</div>${add}`;
};
P.bills = async () => {
  const b = S.bills = await api('bills'), add = manageFinances() ? `<button class="btn ${b.length ? 'ghost' : ''}" data-go="addbill">${I.plus}Add a bill</button>` : '';
  if (!b.length) return `<div class="card">${empty('✅', 'All caught up', 'No unpaid bills. Add bills like rent, Meralco or tuition so nobody forgets.', add)}</div>`;
  const over = b.filter(x => days(x.due) < 0).length;
  return `<div class="stats">${stat('Total unpaid', peso(sum(b, x => x.amount)))}${stat('Overdue', over, over ? 'tx-out' : '')}${stat('Next due', fdate(b[0].due))}</div><div class="card list">${b.map(x => billRow(x, 1)).join('')}</div>${add}${manageFinances() ? '' : '<p class="note center">Only a Parent or family owner can manage bills.</p>'}`;
};
P.goals = async () => {
  const g = S.goals = await api('goals'), add = manageFinances() ? `<button class="btn ${g.length ? 'ghost' : ''}" data-go="addgoal">${I.plus}Create a goal</button>` : '';
  if (!g.length) return `<div class="card">${empty('🎯', 'Start a savings goal', 'Emergency fund, tuition, a family trip: save for it together and watch the progress.', add)}</div>`;
  return g.map(x => { const p = Math.min(100, Math.round(x.saved * 100 / x.target)); return `<div class="card goal"><span class="ring" style="--p:${p}"><span>${p}%</span></span><span class="grow"><b>${esc(x.name)}</b><small>${peso(x.saved)} of ${peso(x.target)}</small><small>${p >= 100 ? '🎉 Goal reached!' : `${peso(x.target - x.saved)} to go`} · ${x.contributions || 0} contribution${x.contributions === 1 ? '' : 's'}</small></span><span class="row-acts">${manageFinances() ? `<button class="iconbtn sm" data-act="editgoal" data-id="${x.id}" aria-label="Edit ${esc(x.name)}">${I.edit}</button>` : ''}<button class="iconbtn sm" data-act="goalhistory" data-id="${x.id}" aria-label="Contribution history for ${esc(x.name)}">${I.list}</button><button class="btn sm soft" data-act="fund" data-id="${x.id}">${I.plus}Add</button></span></div>`; }).join('') + add;
};
const billForm = b => `<form data-f="savebill" class="stack">${b.id ? `<input type="hidden" name="id" value="${b.id}">` : ''}${field('Bill name', `<input name="name" maxlength="120" placeholder="e.g. Meralco, PLDT, Rent" value="${esc(b.name || '')}" required>`)}<div class="two">${field('Amount', money('amount', b.amount ?? ''))}${field('Due date', `<input name="due" type="date" value="${b.due || today()}" required>`)}</div><p class="note">Marking a bill as paid records it as a <b>Bills</b> expense automatically.</p><button class="btn lg">${b.id ? 'Save changes' : 'Add bill'}</button>${b.id ? `<button type="button" class="btn text-danger" data-act="delbill" data-id="${b.id}">${I.trash}Delete bill</button>` : ''}</form>`;
V.addbill = async () => ({ title: 'Add a bill', back: 1, narrow: 1, html: billForm({}) });
V.editbill = async () => ({ title: 'Edit bill', back: 1, narrow: 1, html: billForm(await api(`bills/${S.id}`)) });
V.addgoal = async () => ({ title: 'New savings goal', back: 1, narrow: 1, html: `<form data-f="addgoal" class="stack"><div class="card">${empty('🎯', 'What are you saving for?', 'Everyone in the family can contribute to a goal.')}</div>${field('Goal name', '<input name="name" maxlength="120" placeholder="e.g. Emergency fund" required>')}${field('Target amount', money('target', '', 'min="1"'))}<button class="btn lg">Create goal</button></form>` });

V.members = async () => {
  await loadMe();
  const f = S.me.family;
  let overview=null, overviewError='';
  if(manageFinances()) try { overview=await api(`family/financial-overview?month=${S.reportMonth}&year=${S.reportYear}`); } catch(e) { overviewError=e.message; }
  const familyChart=overview?`<div class="card stack"><div class="between"><div><h3 style="margin:0">Family spending</h3><small class="mu">${overview.period.month}/${overview.period.year} · ${peso(overview.total)} household total</small></div><div class="row-acts"><select data-report-month aria-label="Month">${['January','February','March','April','May','June','July','August','September','October','November','December'].map((m,i)=>`<option value="${i+1}" ${i+1===S.reportMonth?'selected':''}>${m}</option>`).join('')}</select><select data-report-year aria-label="Year">${Array.from({length:Math.max(1,S.reportYear-2019+1)},(_,i)=>S.reportYear-i).map(y=>`<option value="${y}" ${y===S.reportYear?'selected':''}>${y}</option>`).join('')}</select></div></div><div class="stats">${stat('Member spending',peso(overview.member_total))}${stat('Shared / unassigned',peso(overview.shared))}</div>${overview.members.map(m=>`<button class="item" style="width:100%;text-align:left" data-go="memberfinancial" data-id="${m.id}"><span class="grow"><span class="between"><b>${esc(m.name)}</b><small>${peso(m.spent)} spent · ${m.budget?`${peso(Math.max(0,m.remaining))} budget left`:'No budget'}</small></span><span class="nbar"><i class="${m.percent>=100?'neg':''}" style="width:${Math.min(100,m.percent)}%"></i></span></span><span>${m.percent}%</span></button>`).join('')}</div>`:'';
  return { title: esc(f.name), sub: 'Your family', nav: 1, right: meBtn(), html: `<div class="card fam-hero"><span class="avs">${f.members.slice(0, 5).map(m => av(m.name)).join('')}</span><span class="grow"><b>${f.members.length} member${f.members.length === 1 ? '' : 's'}</b><small>${f.plan === 'premium' ? 'Premium' : 'Free'} plan · up to ${f.limit} members</small></span>${f.plan === 'free' && owner() ? `<button class="btn sm soft" data-go="premium">${I.crown}Upgrade</button>` : ''}</div>
  ${familyChart}${overviewError ? `<div class="card"><h3>Family spending summary unavailable</h3><p class="note">${esc(overviewError)}. You can still view family members and invitations.</p></div>` : ''}${owner() ? inviteForm() : '<p class="note">Only the family owner can invite or remove members.</p>'}<h3 class="sec">Members</h3>${memberList()}${inviteList()}` };
};
V.memberfinancial = async () => {
  const [d,alloc,requests]=await Promise.all([api(`family/members/${S.id}/financials?month=${S.memberMonth}&year=${S.memberYear}`),api(`family/allocations?member_id=${S.id}`),api(`family/allowance-requests?member_id=${S.id}`)]), max=Math.max(1,...Object.values(d.month.categories)), trendMax=Math.max(1,...(d.month.trend||[]).map(x=>x.amount)), isSelf=String(S.id)===String(S.me.id), pending=requests.filter(x=>x.status==='pending'), months=['January','February','March','April','May','June','July','August','September','October','November','December'];
  const catEntries=Object.entries(d.month.categories), palette=['#0d9065','#f3ad45','#e16e5d','#5688c9','#9b73c6','#3ba9a4']; let arc=0;
  const slices=catEntries.map(([_,v],i)=>{const from=arc;arc+=d.month.spent?v*100/d.month.spent:0;return `${palette[i%palette.length]} ${from}% ${arc}%`;}).join(',');
  const donut=catEntries.length?`<div class="member-donut" style="background:conic-gradient(${slices})"><span>${peso(d.month.spent)}<small>spent</small></span></div>`:'';
  const reqCard=requests.length?`<div class="card">${cardH('Allowance requests')}${requests.map(x=>`<div class="item"><span class="grow"><b>${x.type==='funded'?'Funded allowance':'Limit increase'} · ${peso(x.amount)}</b><small>${esc(x.reason)} · ${esc(x.status)}${x.response?` · ${esc(x.response)}`:''}</small></span>${manageFinances()&&x.status==='pending'?`<button class="btn sm" data-act="deciderequest" data-id="${x.id}" data-member="${S.id}">Review</button>`:manageFinances()&&x.status==='approved'&&x.type==='funded'?`<button class="btn sm soft" data-act="scheduleallowance" data-id="${x.id}" data-member="${S.id}">Make recurring</button>`:isSelf&&x.status==='pending'?`<button class="link" data-act="cancelrequest" data-id="${x.id}">Cancel</button>`:''}</div>`).join('')}</div>`:'';
  const requestBtn=isSelf?`<button class="btn ghost" data-act="allowancerequest">Request allowance or limit</button>`:'';
  return {title:esc(d.member.name),sub:`${d.member.role} · ${months[S.memberMonth-1]} ${S.memberYear}`,back:1,nav:1,right:meBtn(),html:`<div class="period-filter card"><label class="field"><span>Month</span><select data-member-month>${months.map((name,i)=>`<option value="${i+1}" ${i+1===S.memberMonth?'selected':''}>${name}</option>`).join('')}</select></label><label class="field"><span>Year</span><select data-member-year>${Array.from({length:Math.max(1,S.memberYear-2019+1)},(_,i)=>S.memberYear-i).map(y=>`<option value="${y}" ${y===S.memberYear?'selected':''}>${y}</option>`).join('')}</select></label></div><div class="stats">${stat('Expenses this month',peso(d.month.spent),'tx-out')}${stat('Active limits',alloc.length)}${stat('Pending requests',pending.length)}</div>${requestBtn}${reqCard}<div class="grid"><div class="col"><div class="card">${cardH('Spending trend')}${d.month.trend?.length?d.month.trend.map(x=>`<div class="brow"><span class="mu small">${new Date(`${x.date}T00:00:00`).getDate()}</span><span class="grow">${bar(x.amount/trendMax*100)}</span><span class="amt">${peso(x.amount)}</span></div>`).join(''):'<p class="note">No expenses recorded for this period.</p>'}</div><div class="card">${cardH('Spending by category')}${donut}<div class="list">${catEntries.map(([c,v],i)=>`<div class="brow"><span class="dot" style="background:${palette[i%palette.length]}"></span><span class="grow"><span class="between"><b>${esc(c)}</b><span class="amt">${peso(v)} · ${Math.round(v*100/d.month.spent)}%</span></span></span></div>`).join('')||'<p class="note">No expenses recorded for this period.</p>'}</div></div><div class="card">${cardH('Recent expenses')}${d.transactions.length?`<div class="list">${d.transactions.map(x=>`<div class="item">${catIco(x.category)}<span class="grow"><b>${esc(x.note||x.category)}</b><small>${fdate(x.date)} · Recorded by ${esc(x.recorded_by)}</small></span><span class="amt tx-out">−${peso(x.amount)}</span></div>`).join('')}</div>`:'<p class="note">No recent expenses.</p>'}</div></div><div class="col"><div class="card">${cardH('Budgets & allowance limits')}${alloc.length?alloc.map(x=>`<div class="stack"><div class="between"><b>${esc(x.name)}</b><small>${peso(x.spent)} / ${peso(x.amount)}</small></div>${bar(x.percent,x.percent>=100?'over':x.percent>=80?'warn':'')}<small class="note">${peso(Math.max(0,x.remaining))} remaining · ${esc(x.frequency)}${x.carryover?' · unused limit rolls over':''}${x.next_run_date?` · next payout ${fdate(x.next_run_date)}`:''}${x.status==='insufficient'?' · payment needs funds':''}</small><button class="link" data-act="allocationhistory" data-id="${x.id}">Period history</button></div>`).join(''):'<p class="note">No limits assigned.</p>'}</div></div></div>`};
};

V.reports = async () => {
  const r = await api(`reports?month=${S.reportMonth}&year=${S.reportYear}`), m = r.month, y = r.year, ms = Object.entries(r.months);
  const mx = Math.max(1, ...ms.map(([, v]) => Math.abs(v.income - v.expense)));
  const yearOptions=Array.from({length:Math.max(1,S.reportYear-2019+1)},(_,i)=>S.reportYear-i).map(y=>`<option value="${y}" ${y===S.reportYear?'selected':''}>${y}</option>`).join('');
  const months=['January','February','March','April','May','June','July','August','September','October','November','December'];
  return { title: 'Reports', sub: `${months[S.reportMonth-1]} ${S.reportYear}`, nav: 1, right: meBtn(), html: `<div class="period-filter card"><label class="field"><span>Month</span><select data-report-month>${months.map((name,i)=>`<option value="${i+1}" ${i+1===S.reportMonth?'selected':''}>${name}</option>`).join('')}</select></label><label class="field"><span>Year</span><select data-report-year>${yearOptions}</select></label><button class="link" data-act="resetreports">Reset</button></div><div class="grid"><div class="col">
  <div class="card">${cardH('This month')}<div class="stats">${stat('Income', peso(m.income), 'tx-in')}${stat('Spending', peso(m.expense), 'tx-out')}${stat('Net', peso(m.balance), m.balance < 0 ? 'tx-out' : '')}</div></div>
  <div class="card">${cardH('Where the money went')}${catBreakdown(r.category_totals, m.expense)}</div></div><div class="col">
  <div class="card">${cardH('This year')}<div class="stats">${stat('Income', kpeso(y.income), 'tx-in')}${stat('Spending', kpeso(y.expense), 'tx-out')}</div><h3 class="sec" style="margin:18px 0 8px">Net by month</h3>${ms.map(([k, v]) => { const n = v.income - v.expense; return `<div class="nrow"><span>${new Date(2000, k - 1).toLocaleDateString('en-PH', { month: 'short' })}</span><span class="nbar"><i class="${n < 0 ? 'neg' : ''}" style="width:${Math.abs(n) / mx * 50}%"></i></span><b class="${n < 0 ? 'tx-out' : ''}">${kpeso(n)}</b></div>`; }).join('')}</div>
  <div class="card goal"><span class="ring" style="--p:${Math.min(100, r.savings)}"><span>${r.savings}%</span></span><span class="grow"><b>Savings progress</b><small>Across all family goals</small></span></div>
  ${r.advanced ? advanced(r.advanced, r.category_totals) : lock('Unlock advanced analytics', 'Spending pace, who spent what, and month-to-month changes')}
  ${isPrem() ? `<button class="btn ghost" data-act="export">${I.dl}Export all transactions (CSV)</button>` : lock('Export to CSV with Premium', 'Download your full transaction history')}</div></div>` };
};
const advanced = (a, now) => {
  const people = Object.entries(a.by_member).sort((x, y) => y[1] - x[1]), top = Math.max(1, ...people.map(p => p[1]));
  const cats = [...new Set([...Object.keys(now), ...Object.keys(a.last_month)])].sort((x, y) => (now[y] || 0) - (now[x] || 0));
  const change = c => { const n = now[c] || 0, p = a.last_month[c] || 0; if (!p) return '<span class="badge">New</span>'; const pct = Math.round((n - p) / p * 100); return `<span class="small ${pct > 0 ? 'tx-out' : 'tx-in'}">${pct > 0 ? '▲' : pct < 0 ? '▼' : ''} ${Math.abs(pct)}%</span>`; };
  return `<div class="card">${cardH('Spending pace', '<span class="badge gold">Premium</span>')}<div class="stats">${stat('Daily average', peso(Math.round(a.daily_average)))}${stat('Projected this month', peso(Math.round(a.projected)), a.last_month_total && a.projected > a.last_month_total ? 'tx-out' : '')}${stat('Last month', peso(a.last_month_total))}</div></div>
  <div class="card">${cardH('Who spent what this month')}${people.length ? `<div class="stack">${people.map(([n, v]) => `<div class="brow">${av(n)}<span class="grow"><span class="between"><b>${esc(n)}</b><span class="amt">${peso(v)}</span></span>${bar(v / top * 100)}</span></div>`).join('')}</div>` : '<p class="note">No expenses recorded this month yet.</p>'}</div>
  <div class="card">${cardH('Compared with last month')}${cats.length ? `<div class="list">${cats.map(c => `<div class="item">${catIco(c)}<span class="grow"><b>${esc(c)}</b><small>${peso(now[c] || 0)} vs ${peso(a.last_month[c] || 0)}</small></span>${change(c)}</div>`).join('')}</div>` : '<p class="note">Nothing to compare yet.</p>'}</div>`;
};

const menu = (go, icon, title, sub = '') => `<button class="item" data-go="${go}"><span class="ico">${icon}</span><span class="grow"><b>${title}</b>${sub ? `<small>${sub}</small>` : ''}</span>${I.next}</button>`;
V.profile = async () => {
  const f = S.me.family;
  return { title: 'Profile', back: 1, html: `<div class="profile-layout"><div class="profile-main"><div class="card profile-head"><label class="avatar-edit" title="Change photo">${av(S.me.name, S.avatar, 'lg')}<span class="cam">${I.camera}</span><input type="file" accept="image/jpeg,image/png,image/webp" class="vh" data-avatar aria-label="Change profile photo"></label><span class="grow"><b style="font-size:18px">${esc(S.me.name)}</b><small>${esc(S.me.email)}</small>${f ? `<small>${esc(f.name)} · ${f.owner ? 'Owner' : esc(f.role)}</small>` : ''}${S.avatar ? '<button class="link" style="align-self:flex-start;margin-top:4px" data-act="rmavatar">Remove photo</button>' : ''}</span></div>
  <form data-f="profile" class="card stack"><h3>Personal details</h3>${field('Full name', `<input name="name" maxlength="120" value="${esc(S.me.name)}" required>`)}${field('Email', `<input name="email" type="email" value="${esc(S.me.email)}" required>`, 'Changing your email requires your current password below.')}
  <details class="pwbox"><summary>Password &amp; security</summary><div class="stack">${field('Current password', pw('current_password', 'Your current password', 'autocomplete="current-password"'))}${field('New password', pw('new_password', 'Leave blank to keep it', 'minlength="8" autocomplete="new-password"'))}</div></details>
  <button class="btn">Save changes</button></form></div>
  <aside class="profile-side"><div class="card list">${f ? menu('premium', I.crown, 'Gastos Premium', f.plan === 'premium' ? 'Your family is on Premium' : `Free plan · up to ${f.limit} members`) : ''}${menu('wallets', I.wallet, 'Wallets', 'Cash & cards')}${menu('reports', I.chart, 'Reports & export')}${menu('partners', I.brief, 'Partner services')}</div>
  <button class="btn ghost" data-act="signout">${I.logout}Sign out</button></aside></div>` };
};

const FEATS = ['Up to 10 family members', 'Unlimited budgets', 'Family expense approvals', 'Bill reminders', 'Advanced financial analytics', 'Receipt scanning', 'CSV data export', 'Family wallets and allowance tools'];
const PLANS = [['Family members', '4', '10'], ['Budgets', '3', 'Unlimited'], ['Bills and savings goals', 'Included', 'Included'], ['Expense approval', '—', 'Included'], ['Advanced reports and export', '—', 'Included'], ['Receipt scanning', '—', 'Included'], ['Wallets and allowances', 'Included', 'Included']];
const methodName = m => ({gcash:'GCash · Demo',maya:'Maya · Demo',paymaya:'Maya',card:'Debit/Credit Card'}[m]||m||'—');
V.premium = async () => {
  const [status,history]=await Promise.all([api('subscriptions/status'),api('subscriptions/payments')]), f=S.me.family, active=status.active;
  const priceCard=(period,price,term,save='')=>`<article class="sub-price ${period==='annual'?'featured':''}">${save?`<span class="badge gold">${save}</span>`:''}<small>${period==='annual'?'Annual billing':'Monthly billing'}</small><h3>Family Premium</h3><b class="sub-price-value">₱${price}</b><span>${term}</span><p>One family subscription · up to 10 members</p>${owner()&&(!active||status.payment_mode==='demo')?`<button class="btn ${period==='annual'?'':'ghost'}" data-act="begincheckout" data-period="${period}" data-action="${active?'renew':'purchase'}">${active?'Renew manually':'Choose '+(period==='annual'?'annual':'monthly')}</button>`:''}</article>`;
  const current=`<div class="card sub-current"><div><small class="mu">Current family plan</small><h3>${active?'Family Premium':'Free plan'}</h3><span class="badge ${active?'ok':'warn'}">${active?(status.cancelled_at?'Canceled · access until expiration':'Active Premium'):'Free'}</span></div><span class="grow"></span><button class="btn ghost" data-go="subscription">Manage subscription</button></div>`;
  const table=`<div class="card"><h3>Plan comparison</h3><div class="sub-table-wrap"><table class="cmp"><thead><tr><th>Feature</th><th>Free</th><th class="pc">Premium</th></tr></thead><tbody>${PLANS.map(r=>`<tr><td>${r[0]}</td><td>${r[1]}</td><td class="pc">${r[2]}</td></tr>`).join('')}</tbody></table></div></div>`;
  const payments=history.length?`<div class="card">${cardH('Recent billing history',`<button class="link" data-go="subscription">View all</button>`)}<div class="list">${history.slice(0,3).map(x=>`<button class="item" data-act="viewsubscriptionreceipt" data-id="${x.id}"><span class="grow"><b>${peso(x.amount)} · ${esc(x.period)} plan</b><small>${fdate((x.paid_at||x.created_at||'').slice(0,10))} · ${esc(x.status)} · ${esc(methodName(x.payment_method))}</small></span><span>${I.next}</span></button>`).join('')}</div></div>`:'';
  return {title:'Gastos Premium',sub:'Family subscription',back:1,narrow:1,wide:1,html:`<section class="prem-hero"><span class="crown">${I.crown}</span><h2>More room for what matters</h2><p class="mu">One subscription covers everyone in ${esc(f.name)}. Premium access is shared with your eligible family members.</p></section>${current}<div class="premium-layout"><section class="premium-plans"><div class="sub-prices">${priceCard('monthly',99,'per month')}${priceCard('annual',999,'per year','Save ₱189 · 16%')}</div>${owner()?'<p class="note">Only the family owner can purchase, renew, or cancel this plan.</p>':'<p class="note">Ask the family owner to manage the subscription.</p>'}</section><aside class="premium-details">${table}<details class="card sub-faq"><summary>Frequently asked questions</summary><p><b>When does Premium begin?</b> After the payment provider confirms a successful payment.</p><p><b>Can I cancel?</b> Yes. Access remains through the paid expiration date.</p><p><b>Are these demo payments real?</b> Demo receipts are clearly marked; no money is collected.</p><p><b>Is priority support available?</b> Not yet. Premium includes only features currently implemented in Gastos.</p></details>${payments}</aside></div>`};
};

V.checkout = async () => {
  const status=await api('subscriptions/status'), annual=S.checkoutPeriod==='annual', amount=annual?999:99, action=S.checkoutAction;
  if(!owner())return {title:'Checkout unavailable',sub:'Owner access required',back:1,narrow:1,html:`<div class="card stack"><h2>Ask the family owner</h2><p class="note">Only the family owner can purchase or renew Gastos Premium.</p><button class="btn" data-go="premium">Back to plans</button></div>`};
  if(!['demo','live'].includes(status.payment_mode))return {title:'Checkout unavailable',sub:'Subscription payments are disabled',back:1,narrow:1,html:`<div class="card stack"><h2>Checkout is unavailable</h2><p class="note">This server is not configured for demo or live payments. Your plan has not changed.</p><button class="btn" data-go="premium">Back to plans</button></div>`};
  const now=new Date();
  const mode=status.configured_mode||status.payment_mode, demo=mode==='demo', active=!!status.active;
  const selected=action==='renew'&&status.expires_at?new Date(`${status.expires_at}T00:00:00`):now;
  const end=new Date(selected); if(annual)end.setFullYear(end.getFullYear()+1);else end.setMonth(end.getMonth()+1);
  const liveCard=mode==='live'?`<div class="live-card-fields" data-live-card hidden>${field('Card number','<input name="card_number" inputmode="numeric" autocomplete="cc-number" maxlength="19" placeholder="Card number">')}<div class="two">${field('Expiry month','<input name="exp_month" type="number" min="1" max="12" autocomplete="cc-exp-month" placeholder="MM">')}${field('Expiry year','<input name="exp_year" type="number" min="2026" max="2045" autocomplete="cc-exp-year" placeholder="YYYY">')}</div>${field('Security code','<input name="cvc" type="password" inputmode="numeric" autocomplete="cc-csc" maxlength="4" placeholder="CVC">')}<small class="note">Card details are sent directly to PayMongo using its public key and are never sent to Gastos.</small></div>`:'';
  const demoTest=status.demo_test_outcomes?field('Test payment result','<select name="outcome"><option value="success">Successful payment (default)</option><option value="failed">Failed payment</option><option value="pending">Pending payment</option><option value="cancelled">Canceled payment</option></select>'):'';
  return {title:'Secure checkout',sub:'Family Premium',back:1,narrow:1,wide:1,html:`<div class="checkout-grid"><section class="card stack checkout-summary"><div class="checkout-heading"><span class="crown">${I.crown}</span><div><h2>Review your order</h2><p class="mu">${action==='renew'?'Renew or change the next billing period':'Start your family subscription'}</p></div></div><div class="order-line"><span><b>Family Premium</b><small>${annual?'Annual':'Monthly'} plan · ${annual?'12 months':'1 month'}</small></span><b>₱${amount}.00</b></div><div class="order-line"><span><b>Expected start</b><small>Begins after verified payment</small></span><span>${fdate(iso(selected))}</span></div><div class="order-line"><span><b>Expected expiration</b><small>Calendar ${annual?'year':'month'}</small></span><span>${fdate(iso(end))}</span></div><div class="order-total"><span>Total due</span><b>₱${amount}.00</b></div><p class="note">${annual?'Annual renewal is manual. Save ₱189 compared with 12 monthly payments.':'Renews monthly only after a new successful payment.'} Cancel any time; access continues until expiration.</p></section>
  <form data-f="checkout" class="card stack checkout-method"><h3>Payment method</h3>${demo?'<div class="demo-banner"><b>DEMO CHECKOUT</b><span>No actual payment will be collected. Do not enter payment credentials.</span></div>':''}<fieldset class="field method-options"><legend>Select a method</legend><label class="pay-choice"><input type="radio" name="payment_method" value="${demo?'gcash':'paymaya'}" checked><span class="pay-mark gcash">${demo?'G':'M'}</span><span><b>${demo?'GCash · Demo':'Maya'}</b><small>${demo?'Simulated wallet approval':'PayMongo recurring billing'}</small></span><i></i></label>${demo?`<label class="pay-choice"><input type="radio" name="payment_method" value="maya"><span class="pay-mark maya">M</span><span><b>Maya · Demo</b><small>Simulated wallet approval</small></span><i></i></label>`:''}<label class="pay-choice"><input type="radio" name="payment_method" value="card"><span class="pay-mark cardmark">▰</span><span><b>Debit / credit card</b><small>${demo?'Predefined fictional card':'Visa or Mastercard through PayMongo'}</small></span><i></i></label></fieldset>${liveCard}${demo?'<div class="demo-card"><span>DEMO TEST CARD</span><b>•••• &nbsp;•••• &nbsp;•••• &nbsp;4242</b><small>Fictional details · no card form</small></div>':''}${demoTest}<input type="hidden" name="period" value="${S.checkoutPeriod}"><input type="hidden" name="action" value="${action}"><div class="demo-disclaimer">${demo?'Demo payment only. No real GCash, Maya, card, or OTP details are requested.':'Payment confirmation is verified by PayMongo before Premium is enabled.'}</div><button class="btn lg" data-checkout-submit>${demo?'Continue to demo payment':'Continue to PayMongo'}</button><button type="button" class="link center" data-go="premium">Back to plans</button></form></div>`};
};

V.demoPayment = async () => {
  if(!S.paymentId)return {title:'Checkout',back:1,narrow:1,html:`<div class="card"><h3>Checkout session not found</h3><p class="note">Start a new checkout to continue.</p><button class="btn" data-go="premium">View Premium plans</button></div>`};
  const p=await api(`subscriptions/payments/${S.paymentId}`), amount=p.amount;
  return {title:'Demo payment',sub:'Secure simulated checkout',back:1,narrow:1,html:`<section class="demo-pay card stack"><div class="demo-banner"><b>DEMO PAYMENT · NO ACTUAL MONEY WILL BE CHARGED</b><span>This is a Gastos simulation, not a GCash, Maya, or bank sign-in. No credentials or OTPs are collected.</span></div><div class="demo-merchant"><img src="/logo.svg" alt=""><span><small>Merchant</small><b>Gastos</b></span><span class="grow"></span><span class="badge">${esc(methodName(p.payment_method))}</span></div><div class="demo-amount"><small>Subscription charge</small><b>₱${amount}.00</b><span>Family Premium · ${p.period==='annual'?'12 months':'1 month'}</span></div>${p.payment_method==='card'?'<div class="demo-card"><span>FICTIONAL DEMO CARD</span><b>•••• &nbsp;•••• &nbsp;•••• &nbsp;4242</b><small>Cardholder: Gastos Demo Member · No card data entered</small></div>':`<div class="demo-account"><small>Fictional ${esc(p.payment_method)} wallet</small><b>09•• ••• 0420</b><span>Demo account · no sign-in required</span></div>`}${p.status==='pending'?`<form data-f="demopayment" class="stack"><input type="hidden" name="id" value="${p.id}">${statusDemoOutcome(p)}<button class="btn lg" data-checkout-submit>Confirm Demo Payment · ₱${amount}.00</button><button type="button" class="btn ghost" data-act="cancel-demo-payment" data-id="${p.id}">Cancel payment</button></form>`:`<div class="card"><b>Payment ${esc(p.status)}</b><p class="note">${esc(p.demo_notice||'No money was charged.')}</p>${['failed','cancelled'].includes(p.status)?`<button class="btn" data-act="retry-payment" data-period="${p.period}">Retry payment</button>`:''}<button class="btn ghost" data-go="premium">Return to Premium plans</button></div>`}</section>`};
};
function statusDemoOutcome(p){return p.demo_test_outcomes?field('Test outcome','<select name="outcome"><option value="success">Success (default)</option><option value="failed">Failure</option><option value="pending">Pending</option><option value="cancelled">Cancel</option></select>'):`<input type="hidden" name="outcome" value="${esc(S.paymentOutcome||'success')}">`}

V.paymentSuccess = async () => {
  const id=S.paymentReceiptId||S.paymentId; if(!id)return {title:'Payment status',back:1,narrow:1,html:`<div class="card">No receipt was selected.</div>`};
  const p=await api(`subscriptions/payments/${id}`), success=p.status==='succeeded';
  return {title:success?'Payment successful':'Payment details',sub:p.payment_mode==='demo'?'Simulated payment':'Verified subscription payment',back:1,narrow:1,wide:1,html:`<section class="payment-success card stack"><div class="success-mark">${success?'✓':'!'}</div><h2>${success?'Welcome to Gastos Premium!':'Payment '+esc(p.status)}</h2><p class="mu">${success?'Premium features are now available to your eligible family members.':'The subscription has not been activated by this payment.'}</p>${p.demo_notice?`<div class="demo-banner"><b>${esc(p.demo_notice)}</b></div>`:''}<div class="order-line"><span>Plan</span><b>Family Premium · ${esc(p.period)}</b></div><div class="order-line"><span>Amount</span><b>${peso(p.amount)}</b></div><div class="order-line"><span>Payment method</span><b>${esc(methodName(p.payment_method))}</b></div><div class="order-line"><span>Reference</span><b class="receipt-ref">${esc(p.reference)}</b></div><div class="order-line"><span>Status</span><b class="badge ${success?'ok':'warn'}">${esc(p.status)}</b></div>${p.start_date?`<div class="order-line"><span>Subscription period</span><b>${fdate(p.start_date)} – ${p.expires_at?fdate(p.expires_at):'—'}</b></div>`:''}<div class="actions"><button class="btn" data-go="subscription">View subscription</button><button class="btn ghost" data-go="home">Continue to dashboard</button></div></section>`};
};

V.paymentResult = async () => {
  try {
    const verified=await api('subscriptions/verify','POST',{subscription_id:S.paymentSubscriptionId});
    if(verified.status==='active') {
      let payment=verified.payment;
      if(!payment){const rows=await api('subscriptions/payments');payment=rows.find(x=>x.subscription_id===S.paymentSubscriptionId&&x.status==='succeeded');}
      if(payment){S.paymentReceiptId=payment.id;history.replaceState(null,'',`${location.pathname}?payment_receipt=${payment.id}`);return V.paymentSuccess();}
    }
    const status=await api('subscriptions/status'), pending=verified.status==='pending';
    return {title:'Payment status',sub:'PayMongo verification',back:1,narrow:1,html:`<div class="card stack"><div class="success-mark ${pending?'pending':''}">${pending?'…':'!'}</div><h2>${pending?'Payment is processing':'Payment not completed'}</h2><p class="note">${pending?'PayMongo has not confirmed payment yet. Premium remains locked until confirmation. Refresh to check again.':'The payment was not confirmed, so Premium was not activated. You can retry checkout.'}</p><div class="order-line"><span>Selected plan</span><b>${esc(status.period||'monthly')} · ${status.amount?peso(status.amount):'—'}</b></div><div class="actions"><button class="btn" data-act="check-payment-status">Check again</button><button class="btn ghost" data-go="premium">View plans</button></div></div>`};
  } catch(e) { return {title:'Payment status',sub:'Verification unavailable',back:1,narrow:1,html:`<div class="card stack"><h2>We couldn’t verify the payment yet</h2><p class="note">${esc(e.message)} Premium will stay locked until the provider confirms the payment.</p><button class="btn" data-act="check-payment-status">Try verification again</button></div>`}; }
};

V.subscription = async () => {
  const [s,payments]=await Promise.all([api('subscriptions/status'),api('subscriptions/payments')]);
  const active=s.active, label=active?(s.cancelled_at?'Canceled · access through expiration':'Active Premium'):(s.status==='pending_payment'?'Pending payment':s.status==='expired'?'Expired':'Free');
  const billing=payments.length?`<div class="card">${cardH('Billing history')}<div class="list">${payments.map(p=>`<button class="item" data-act="viewsubscriptionreceipt" data-id="${p.id}"><span class="grow"><b>${peso(p.amount)} · ${esc(p.period)} Premium</b><small>${p.paid_at?fdate(p.paid_at.slice(0,10)):fdate(p.created_at.slice(0,10))} · ${esc(methodName(p.payment_method))} · ${esc(p.status)}</small></span><span>${I.next}</span></button>`).join('')}</div></div>`:empty('🧾','No billing history','Payments appear here after checkout.') ;
  const dates=s.start_date?`<div class="order-line"><span>Started</span><b>${fdate(s.start_date)}</b></div><div class="order-line"><span>Access through</span><b>${s.expires_at?fdate(s.expires_at):'—'}</b></div>`:'';
  const renewalNote=s.payment_mode==='live'&&active?'Your PayMongo subscription renews automatically. Cancel anytime; access remains through the paid expiration date.':'Renewals are manual. Existing financial data is kept if access expires.';
  return {title:'Manage subscription',sub:'Billing for '+esc(S.me.family.name),back:1,narrow:1,wide:1,html:`<div class="subscription-layout"><div class="card stack"><div class="between"><div><small class="mu">Current plan</small><h2>${active?'Family Premium':'Free plan'}</h2></div><span class="badge ${active?'ok':'warn'}">${label}</span></div>${s.period?`<div class="order-line"><span>Billing cycle</span><b>${esc(s.period)} · ₱${s.amount}.00</b></div>`:''}${dates}<div class="order-line"><span>Payment mode</span><b>${esc(s.payment_mode||'—')}</b></div><p class="note">Premium is shared across your family. ${renewalNote}</p>${!active&&owner()?`<div class="actions"><button class="btn" data-act="begincheckout" data-period="monthly" data-action="${s.status==='expired'?'renew':'purchase'}">${s.status==='expired'?'Renew':'Upgrade'} · Monthly</button><button class="btn ghost" data-act="begincheckout" data-period="annual" data-action="${s.status==='expired'?'renew':'purchase'}">Annual · Save ₱189</button></div>`:''}${active&&owner()?`<div class="actions">${s.payment_mode==='demo'?`<button class="btn ghost" data-act="begincheckout" data-period="${s.period||'monthly'}" data-action="renew">Renew subscription</button>`:''}<button class="btn danger" data-act="cancel-subscription">${s.payment_mode==='live'?'Cancel automatic renewal':'Cancel subscription'}</button></div>`:''}${!owner()?'<p class="note">Only the family owner can purchase, renew, or cancel.</p>':''}</div><aside>${billing}</aside></div>`};
};
V.partners = async () => ({ title: 'Partner services', back: 1, narrow: 1, html: `<p class="note">Optional services from participating partners. Gastos never shares your data without your permission.</p><div class="card list">${[['🏦', 'Banks & digital wallets', 'Access participating financial services'], ['🛡️', 'Insurance', 'Explore participating insurance providers'], ['🛒', 'Utilities & groceries', 'Household service offers and referrals'], ['🎓', 'Education', 'Participating school and tuition services']].map((a, i) => `<div class="item"><span class="cat" style="--h:${i * 80 + 20}">${a[0]}</span><span class="grow"><b>${a[1]}</b><small>${a[2]}</small></span></div>`).join('')}</div>` });

/* ---------- Rendering & navigation ---------- */
const TABS = [['home', 'Home', 'home'], ['tx', 'Activity', 'list'], ['plan', 'Plan', 'plan'], ['members', 'Family', 'users']];
let renderGeneration=0;
const nav = () => {
  const a = t => `<button data-tab="${t[0]}" class="tab ${S.view === t[0] ? 'on' : ''}" ${S.view === t[0] ? 'aria-current="page"' : ''}>${I[t[2]]}<span>${t[1]}</span></button>`;
  return `<nav class="nav" aria-label="Main">${a(TABS[0])}${a(TABS[1])}<button class="fab" data-go="addtx" data-k="expense" aria-label="Add transaction">${I.plus}</button>${TABS.slice(2).map(a).join('')}</nav>`;
};
async function render() {
  const view = S.view, generation=++renderGeneration, pg = document.getElementById('progress'), slow = setTimeout(() => pg.className = 'on', 120);
  try {
    const v = await V[view]();
    if (view !== S.view || generation!==renderGeneration) return;
    const back = v.back || (!v.nav && S.stack.length);
    app.className = v.bare ? 'bare' : v.nav ? 'withnav' : '';
    app.innerHTML = v.bare ? `<main class="bare">${v.html}</main>` : (v.nav ? nav() : '') +
      `<div class="page ${v.narrow ? 'narrow' : ''} ${v.wide ? 'wide' : ''} ${v.wallet ? 'wallet-page' : ''}"><header class="top">${back ? `<button class="iconbtn" data-back aria-label="Back">${I.back}</button>` : ''}<div class="ttl">${v.sub ? `<small>${v.sub}</small>` : ''}<h1>${v.title}</h1></div>${v.right || ''}</header><main>${v.html}</main></div>`;
    app.querySelectorAll('form[data-f="savetx"]').forEach(form=>syncKindPanels(form,form.querySelector('[name=kind]:checked')?.value||'expense'));
    app.querySelectorAll('form[data-f="savewallet"]').forEach(form=>{syncWalletFunding(form,form.querySelector('[data-wallet-funding]')?.value||'existing');const type=form.querySelector('[name=card_type]:checked');if(type)syncWalletCardType(form,type.value);});
    const t = document.createElement('div'); t.innerHTML = v.title || '';
    document.title = (t.textContent ? t.textContent + ' · ' : '') + 'Gastos';
    scrollTo(0, 0);
    app.querySelector('[autofocus]')?.focus();
  } catch (e) { toast(e.message, 1); if (!localStorage.t && view !== 'welcome') { S.view = 'welcome'; S.stack = []; render(); } }
  finally { clearTimeout(slow); pg.className = ''; }
}
// Every go() adds a browser history entry, so the phone's Back button walks back through screens.
const go = v => { closeSheet(); S.stack.push(S.view); S.view = v; history.pushState(null, ''); render(); };
const tab = v => { closeSheet(); S.stack = []; S.view = v; render(); };
const back = () => { closeSheet(); if (S.stack.length) return history.back(); S.view = S.me ? (S.me.family ? 'home' : 'family') : 'welcome'; render(); };
addEventListener('popstate', () => {
  closeSheet();
  if (S.stack.length) S.view = S.stack.pop();
  else if (S.me?.family && S.view !== 'home') S.view = 'home';
  else return history.back(); // an entry left over from before tab() reset the stack: keep going
  render();
});
async function loadMe() { const [me, p] = await Promise.all([api('me'), api('profile')]); S.me = me; S.avatar = p.avatar_data; }
async function enter() { await loadMe(); S.stack = []; S.view = S.inviteInfo ? 'join' : S.paymentReceiptId ? 'paymentSuccess' : S.paymentId ? 'demoPayment' : S.paymentSubscriptionId ? 'paymentResult' : S.me.family ? 'home' : 'family'; render(); }

async function copy(text) { try { await navigator.clipboard.writeText(text); toast('Link copied'); } catch { toast('Copy failed: select the link and copy it manually', 1); } }
const showLink = (link, email) => sheet(`<h3>Share the invite link</h3><p class="mu">Email delivery isn't set up, so send this link to <b>${esc(email)}</b> yourself (Messenger, Viber or SMS work great). It expires in 7 days.</p><input id="lnk" value="${esc(link)}" readonly onclick="this.select()"><div class="actions">${navigator.share ? `<button class="btn ghost" data-act="sharelink">${I.share}Share</button>` : ''}<button class="btn" data-act="copyfield">${I.copy}Copy link</button></div>`);
async function pickAvatar(file) {
  const img = await createImageBitmap(file), n = Math.min(img.width, img.height), c = document.createElement('canvas');
  c.width = c.height = Math.min(320, n);
  c.getContext('2d').drawImage(img, (img.width - n) / 2, (img.height - n) / 2, n, n, 0, 0, c.width, c.height);
  await api('profile', 'PUT', { avatar_data: c.toDataURL('image/jpeg', .85) }); await loadMe(); toast('Photo updated'); render();
}

/* ---------- Receipt scanning (Premium) ---------- */
const OCR_SRC = 'https://cdn.jsdelivr.net/npm/tesseract.js@5.1.1/dist/tesseract.min.js';
const loadOcr = () => window.Tesseract ? Promise.resolve() : new Promise((ok, no) => document.head.append(Object.assign(document.createElement('script'), { src: OCR_SRC, onload: ok, onerror: no })));
// The receipt's total: the biggest peso amount on a "total"/"amount due" line, else the biggest amount anywhere.
const receiptTotal = text => {
  const amounts = l => (l.match(/\d{1,3}(?:,\d{3})+\.\d{2}|\d+\.\d{2}/g) || []).map(n => +n.replace(/,/g, ''));
  const lines = text.split('\n'), keyed = lines.filter(l => /total|amount due|amt due/i.test(l) && !/sub ?total|vatable|vat amount|change|tender/i.test(l)).flatMap(amounts);
  const all = keyed.length ? keyed : lines.flatMap(amounts);
  return all.length ? Math.max(...all) : null;
};
function setReceipt(form, url) {
  if (!form.receipt_data) form.append(Object.assign(document.createElement('input'), { type: 'hidden', name: 'receipt_data' }));
  form.receipt_data.value = url;
  document.getElementById('rcpt').innerHTML = receiptBlock(url);
}
async function scanReceipt(file, form) {
  const img = await createImageBitmap(file), k = Math.min(1, 1200 / Math.max(img.width, img.height)), c = document.createElement('canvas');
  c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
  c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
  setReceipt(form, c.toDataURL('image/jpeg', .8));
  toast('Reading the receipt…');
  let total = null;
  try { await loadOcr(); total = receiptTotal((await Tesseract.recognize(c, 'eng')).data.text); }
  catch { return toast('Receipt attached. Reading it needs an internet connection, so enter the amount yourself.', 1); }
  if (!form.isConnected) return;
  if (!total) return toast('Receipt attached, but the total was unclear. Enter the amount yourself.', 1);
  form.amount.value = total; toast(`Found the total: ${peso(total)}. Check it before saving.`);
}

/* ---------- Form submissions ---------- */
const F = {
  async signup(d) { if (d.password !== d.password2) throw new Error('Passwords do not match'); delete d.password2; localStorage.t = (await api('signup', 'POST', d)).token; S.invite = S.inviteInfo = null; await enter(); },
  async signin(d) { localStorage.t = (await api('signin', 'POST', d)).token; await enter(); },
  async checkout(d) {
    const method=d.payment_method;
    const checkout=await api('subscriptions/checkout','POST',{period:d.period,action:d.action,payment_method:method,idempotency_key:crypto.randomUUID()});
    if(checkout.mode==='demo') { S.paymentId=checkout.payment_id; S.paymentOutcome=d.outcome||'success'; history.replaceState(null,'',`${location.pathname}?demo_payment=${checkout.payment_id}`);go('demoPayment');return; }
    const publicKey=checkout.public_key, billing={name:S.me.name,email:S.me.email};
    let attributes={type:method==='card'?'card':'paymaya',billing};
    if(method==='card') {
      if(!d.card_number||!d.exp_month||!d.exp_year||!d.cvc)throw new Error('Enter the card details to continue.');
      attributes.details={card_number:d.card_number.replace(/\s/g,''),exp_month:Number(d.exp_month),exp_year:Number(d.exp_year),cvc:d.cvc};
    }
    const auth={Authorization:'Basic '+btoa(`${publicKey}:`),'Content-Type':'application/json'};
    const pmResponse=await fetch('https://api.paymongo.com/v1/payment_methods',{method:'POST',headers:auth,body:JSON.stringify({data:{attributes}})});
    const pm=await pmResponse.json().catch(()=>({}));
    if(!pmResponse.ok||!pm.data?.id)throw new Error(pm.errors?.[0]?.detail||'PayMongo could not set up that payment method. Try again.');
    if(method==='card')for(const name of ['card_number','exp_month','exp_year','cvc']){const input=document.querySelector(`[data-f="checkout"] [name="${name}"]`);if(input)input.value='';delete d[name];}
    const attach=await fetch(`https://api.paymongo.com/v1/payment_intents/${encodeURIComponent(checkout.payment_intent_id)}/attach`,{method:'POST',headers:auth,body:JSON.stringify({data:{attributes:{payment_method:pm.data.id,client_key:checkout.client_key,return_url:checkout.return_url}}})});
    const intent=await attach.json().catch(()=>({}));
    if(!attach.ok)throw new Error(intent.errors?.[0]?.detail||'PayMongo could not start the payment. You can retry checkout.');
    const attrs=intent.data?.attributes||{};
    const redirect=attrs.next_action?.redirect?.url;
    if(redirect) { window.location.assign(redirect); return; }
    S.paymentSubscriptionId=checkout.subscription_id;
    if(attrs.status==='succeeded') {
      const verified=await api('subscriptions/verify','POST',{subscription_id:checkout.subscription_id});
      if(verified.payment){S.paymentResult=verified.payment;S.paymentReceiptId=verified.payment.id;history.replaceState(null,'',`${location.pathname}?payment_receipt=${verified.payment.id}`);S.view='paymentSuccess';await loadMe();render();return;}
    }
    S.view='paymentResult';render();
  },
  async demopayment(d, form) {
    const button=form?.querySelector('[data-checkout-submit]'), label=button?.textContent;
    if(button)button.textContent='Processing demo payment…';
    form?.setAttribute('aria-busy','true');
    let result;
    try { result=await api(`subscriptions/payments/${d.id}/process`,'POST',{outcome:d.outcome||'success'}); }
    catch(error) { if(button?.isConnected)button.textContent=label;form?.removeAttribute('aria-busy');throw error; }
    S.paymentResult=result.payment;
    if(result.payment.status==='succeeded') {
      S.paymentReceiptId=result.payment.id;
      history.replaceState(null,'',`${location.pathname}?payment_receipt=${result.payment.id}`);
      await loadMe();S.view='paymentSuccess';render();
    } else { toast(result.payment.status==='pending'?'Payment is pending. Premium is not active yet.':`Payment ${result.payment.status}. Premium was not activated.`,result.payment.status!=='pending');render(); }
  },
  async forgot(d) { await api('password-reset/request', 'POST', d); S.resetSent = d.email; render(); },
  async reset(d) { if (d.password !== d.password2) throw new Error('Passwords do not match'); await api('password-reset/complete', 'POST', { token: S.reset, password: d.password }); S.reset = null; toast('Password updated. Please sign in.'); S.stack = []; S.view = 'signin'; render(); },
  async family(d) { await api('family', 'POST', d); await loadMe(); S.stack = []; S.view = 'invite'; render(); },
  async invite(d, f) {
    const r = await api('invite', 'POST', d); f.reset(); await loadMe(); await render();
    r.invitation.delivery === 'sent' ? toast(`Invitation emailed to ${d.email}`) : showLink(r.invitation.link, d.email);
  },
  async savetx({ id, ...d }) { const r = await api(id ? `transactions/${id}` : 'transactions', id ? 'PUT' : 'POST', d); toast(r.status === 'pending' ? 'Sent to the family owner for approval' : id ? 'Changes saved' : 'Transaction added'); back(); },
  async upgrade(d) { await api('upgrade', 'POST', d); closeSheet(); await loadMe(); toast('Welcome to Premium! 🎉'); render(); },
  async savebill({ id, ...d }) { await api(id ? `bills/${id}` : 'bills', id ? 'PUT' : 'POST', d); toast(id ? 'Bill updated' : 'Bill added'); S.plan = 'bills'; if(document.querySelector('.scrim')){closeSheet();render();}else back(); },
  async addgoal(d) { await api('goals', 'POST', d); toast('Goal created'); S.plan = 'goals'; if(document.querySelector('.scrim')){closeSheet();render();}else back(); },
  async savegoal({ id, ...d }) { await api(`goals/${id}`, 'PUT', d); closeSheet(); toast('Goal updated'); render(); },
  async paybill({ id, wallet_id }) { await api(`bills/${id}/pay`, 'POST', { wallet_id }); closeSheet(); toast('Bill marked as paid'); render(); },
  async savewallet({ id, ...d }) { await api(id ? `wallets/${id}` : 'wallets', id ? 'PUT' : 'POST', d); toast(id ? 'Wallet updated' : 'Wallet added'); if (id) back(); else tab('wallets'); },
  async reclassifyopening(d) { await api(`wallets/${d.id}/reclassify-opening`,'POST',d); closeSheet(); toast('Opening funds recorded as income without changing the wallet balance'); render(); },
  async walletadjust(d) { await api(`wallets/${d.id}/adjust`, 'POST', { amount: d.amount, reason: d.reason, date: d.date }); closeSheet(); toast('Balance adjustment saved'); render(); },
  async transfer(d) { const r = await api('wallet-transfers', 'POST', d); toast(r.duplicate ? 'Transfer already recorded' : 'Transfer complete'); back(); },
  async saveallocation(d) { await api('family/allocations','POST',d); closeSheet(); toast(d.kind==='funded_allowance'?'Recurring allowance scheduled':'Member limit assigned'); render(); },
  async allowancerequest(d) { if(d.type==='funded')delete d.allocation_id;else delete d.target_wallet_id; await api('family/allowance-requests','POST',d); closeSheet(); toast('Request sent to your family manager'); render(); },
  async deciderequest({id,decision,from_wallet_id,response}) { await api(`family/allowance-requests/${id}/decision`,'POST',{decision,from_wallet_id,response}); closeSheet(); toast(decision==='approve'?'Request approved':'Request declined'); render(); },
  async savebudget({ id, ...d }) { await api(id ? `budgets/${id}` : 'budgets', id ? 'PUT' : 'POST', d); closeSheet(); toast('Budget saved'); render(); },
  async fund(d) { const g = S.goals.find(x => x.id == d.id); await api(`goals/${d.id}/add`, 'POST', { amount: d.amount, note: d.note || '' }); closeSheet(); toast(`Added ${peso(d.amount)} to ${g?.name || 'goal'}`); render(); },
  async profile(d) {
    const b = { name: d.name, email: d.email };
    if (d.current_password) b.current_password = d.current_password;
    if (d.new_password) b.new_password = d.new_password;
    const r = await api('profile', 'PUT', b);
    if (r.token) localStorage.t = r.token;
    await loadMe(); toast('Profile updated'); render();
  },
};

/* ---------- Click actions ---------- */
const A = {
  resetreports() { S.reportMonth=new Date().getMonth()+1; S.reportYear=new Date().getFullYear(); S.reportPeriod='month'; S.reportFrom=S.reportTo=''; render(); },
  cleartxfilters() { S.txFrom=S.txTo=S.txMember=S.txCategory=S.txWallet=S.txStatus=''; S.q=''; S.filter='all'; render(); },
  async allowancerequest() {
    const [alloc,ws]=await Promise.all([api('family/allocations'),api('wallets')]);
    sheet(`<h3>Request allowance support</h3><form data-f="allowancerequest" class="stack">${field('Request','<select name="type" data-request-type><option value="funded">Funded allowance</option><option value="limit">Increase a spending limit</option></select>')}<label class="field" data-request-wallet><span>Receive funds in</span><select name="target_wallet_id" ${ws.wallets.length?'required':'disabled'}>${ws.wallets.map(w=>`<option value="${w.id}">${esc(w.name)} · ${peso(w.balance)}</option>`).join('')}</select>${ws.wallets.length?'':'<small>Add a wallet before requesting a funded allowance.</small>'}</label><label class="field" data-request-allocation hidden><span>Spending limit</span><select name="allocation_id">${alloc.map(a=>`<option value="${a.id}">${esc(a.name)} · ${peso(a.amount)}</option>`).join('')}</select>${alloc.length?'':'<small>No spending limits are assigned to you yet.</small>'}</label>${field('Amount',money('amount',''))}${field('Reason','<input name="reason" maxlength="200" placeholder="What do you need it for?" required>')}<div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn" ${!ws.wallets.length?'disabled':''}>Send request</button></div></form>`);
    if(!alloc.length){const sel=document.querySelector('[data-request-type] option[value="limit"]');if(sel)sel.disabled=true;}
  },
  async deciderequest(id,el) {
    const requests=await api(`family/allowance-requests?member_id=${el.dataset.member}`), req=requests.find(x=>String(x.id)===String(id));
    if(req?.type==='limit'){sheet(`<h3>Review limit request</h3><p class="mu">${esc(req.member)} requests ${peso(req.amount)}: ${esc(req.reason)}</p><form data-f="deciderequest" class="stack"><input type="hidden" name="id" value="${id}"><input type="hidden" name="decision" value="approve">${field('Response (optional)','<input name="response" maxlength="200">')}<div class="actions"><button type="button" class="btn ghost" data-act="rejectrequest" data-id="${id}">Decline</button><button class="btn">Approve increase</button></div></form>`);return;}
    const ws=(await api('wallets')).wallets;
    sheet(`<h3>Review funded allowance</h3><p class="mu">${esc(req?.member||'Member')} requests ${peso(req?.amount)}: ${esc(req?.reason||'')}</p><form data-f="deciderequest" class="stack"><input type="hidden" name="id" value="${id}"><input type="hidden" name="decision" value="approve">${field('Pay from','<select name="from_wallet_id">'+ws.map(w=>`<option value="${w.id}">${esc(w.name)} · ${peso(w.balance)}</option>`).join('')+'</select>')}${field('Response (optional)','<input name="response" maxlength="200">')}<div class="actions"><button type="button" class="btn ghost" data-act="rejectrequest" data-id="${id}">Decline</button><button class="btn" ${ws.length?'':'disabled'}>Approve &amp; transfer</button></div></form>`);
  },
  async rejectrequest(id) { await api(`family/allowance-requests/${id}/decision`,'POST',{decision:'reject'}); closeSheet(); toast('Request declined'); render(); },
  async cancelrequest(id) { await api(`family/allowance-requests/${id}/cancel`,'POST'); toast('Request canceled'); render(); },
  async setallocation(id) { sheet(`<h3>Assign a member limit</h3><form data-f="saveallocation" class="stack"><input type="hidden" name="member_id" value="${id}">${field('Type','<select name="kind"><option value="budget">Spending budget</option><option value="allowance_limit">Allowance spending limit</option></select>')}${field('Name','<input name="name" maxlength="100" placeholder="School allowance" required>')}${field('Amount',money('amount',''))}${field('Frequency','<select name="frequency"><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly" selected>Monthly</option><option value="once">One time</option><option value="custom">Custom period</option></select>')}${field('Category (optional)','<input name="category" maxlength="60">')}<label class="field row"><input name="carryover" type="checkbox"><span>Carry unused limit into the next period</span></label>${field('Start date',`<input name="start_date" type="date" value="${today()}" required>`)}${field('End date (optional)','<input name="end_date" type="date">')}<button class="btn">Save limit</button></form>`); },
  async scheduleallowance(id,el) {
    const [requests,ws]=await Promise.all([api(`family/allowance-requests?member_id=${el.dataset.member}`),api('wallets')]),req=requests.find(x=>String(x.id)===String(id));
    if(!req||req.status!=='approved'||req.type!=='funded')throw new Error('Approve a funded request before scheduling it');
    sheet(`<h3>Schedule recurring allowance</h3><p class="mu">The approved request is the first payment. Repeats start with the next ${esc(req.reason||'allowance')} period.</p><form data-f="saveallocation" class="stack"><input type="hidden" name="kind" value="funded_allowance"><input type="hidden" name="request_id" value="${id}">${field('Allowance name',`<input name="name" maxlength="100" value="${esc(req.reason)}" required>`)}${field('Amount per period',money('amount',req.amount))}${field('Repeat','<select name="frequency"><option value="weekly" selected>Weekly</option><option value="daily">Daily</option><option value="monthly">Monthly</option></select>')}${field('Pay from','<select name="source_wallet_id">'+ws.wallets.map(w=>`<option value="${w.id}">${esc(w.name)} · ${peso(w.balance)}</option>`).join('')+'</select>')}${field('Start date',`<input name="start_date" type="date" value="${today()}" required>`)}${field('End date (optional)','<input name="end_date" type="date">')}<p class="note">Money transfers automatically on each due date. If the source wallet is short, the period stays unpaid and retries on the next allowance run.</p><div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn" ${ws.wallets.length?'':'disabled'}>Schedule</button></div></form>`);
  },
  async allocationhistory(id) {
    const rows=await api(`family/allocations/${id}/history`);
    const body=rows.length?`<div class="card list">${rows.map(x=>`<div class="item"><span class="grow"><b>${fdate(x.period_start)} – ${fdate(x.period_end)}</b><small>Allocated ${peso(x.allocated)} · Spent ${peso(x.spent)} · ${esc(x.status)}${x.carryover_in?` · ${peso(x.carryover_in)} carried in`:''}</small></span><span class="amt">${peso(x.remaining)} left</span></div>`).join('')}</div>`:empty('🗓️','No periods yet','Past and current periods will appear here.');
    sheet(`<h3>Allowance period history</h3>${body}`);
  },
  finish: () => tab('home'),
  toSignin() { S.resetSent = null; S.stack = []; S.view = 'signin'; render(); },
  signout() { localStorage.removeItem('t'); S.me = S.avatar = null; tab('welcome'); },
  peek(_, el) { const i = el.previousElementSibling, show = i.type === 'password'; i.type = show ? 'text' : 'password'; el.textContent = show ? 'Hide' : 'Show'; el.setAttribute('aria-label', show ? 'Hide password' : 'Show password'); },
  async accept() { await api(`invitations/${encodeURIComponent(S.invite)}/accept`, 'POST'); toast(`Welcome to ${S.inviteInfo.family}!`); S.invite = S.inviteInfo = null; await enter(); },
  async pay(id) {
    const b = S.bills.find(x => x.id == id), ws = (await api('wallets')).wallets;
    sheet(`<h3>Mark ${esc(b?.name || 'bill')} as paid?</h3><p class="mu">This records ${peso(b?.amount)} as a Bills expense dated today.</p><form data-f="paybill" class="stack"><input type="hidden" name="id" value="${id}">${walletChips(ws)}<div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn">Mark as paid</button></div></form>`);
  },
  async editgoal(id) {
    const g = S.goals.find(x => x.id == id);
    sheet(`<h3>Edit goal</h3><form data-f="savegoal" class="stack"><input type="hidden" name="id" value="${id}">${field('Goal name', `<input name="name" maxlength="120" value="${esc(g.name)}" required>`)}${field('Target amount', money('target', g.target), `At least ${peso(g.saved)}, the amount already saved.`)}<div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn">Save goal</button></div><button type="button" class="btn text-danger" data-act="delgoal" data-id="${id}">${I.trash}Delete goal</button></form>`);
  },
  async delgoal(id) { if (!await ask('Delete this goal?', 'Its contribution history is deleted too. This can\'t be undone.', 'Delete', 1)) return; await api(`goals/${id}`, 'DELETE'); toast('Goal deleted'); render(); },
  async delbill(id) { if (!await ask('Delete this bill?', 'It will be removed from your family\'s reminders.', 'Delete', 1)) return; await api(`bills/${id}`, 'DELETE'); toast('Bill deleted'); back(); },
  async deltx(id) { if (!await ask('Delete this transaction?', 'This can\'t be undone and will update your family\'s totals.', 'Delete', 1)) return; await api(`transactions/${id}`, 'DELETE'); toast('Transaction deleted'); back(); },
  budget(id) {
    const x = S.budgets.find(b => b.id == id) || {}, cats = [...CATS.expense];
    if (x.category && !cats.includes(x.category)) cats.push(x.category);
    sheet(`<h3>${x.id ? 'Edit budget' : 'Set a monthly budget'}</h3><form data-f="savebudget" class="stack">${x.id ? `<input type="hidden" name="id" value="${x.id}">` : ''}${field('Category', `<select name="category">${cats.map(c => `<option value="${esc(c)}" ${c === x.category ? 'selected' : ''}>${EMO[c] || '🏷️'} ${esc(c)}</option>`).join('')}</select>`)}${field('Monthly limit', money('monthly_limit', x.monthly_limit ?? ''))}<div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn">Save budget</button></div>${x.id ? `<button type="button" class="btn text-danger" data-act="delbudget" data-id="${x.id}">${I.trash}Remove budget</button>` : ''}</form>`);
  },
  walletadjust(id) {
    const w = S.wd, credit = isCredit(w), cur = Math.max(0, credit ? w.owed : w.balance);
    sheet(`<h3>${credit ? 'Update amount owed' : 'Adjust balance'}</h3><p class="mu">Enter the actual amount. This creates an auditable correction without counting as income or spending.</p><form data-f="walletadjust" class="stack"><input type="hidden" name="id" value="${id}"><label class="amount"><span>₱</span><input name="amount" type="number" inputmode="decimal" step="0.01" min="0" placeholder="0" value="${cur}" aria-label="New amount" required></label>${field('Reason','<input name="reason" maxlength="200" placeholder="Reconciled with bank statement" required>')}${field('Date',`<input name="date" type="date" value="${today()}" required>`)}<div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn">Save adjustment</button></div></form>`);
  },
  reclassifyopening(id) {
    const w=S.wd,members=S.me?.family?.members||[];
    if(!w||w.opening_balance<=0)return toast('There are no opening funds left to reclassify',1);
    sheet(`<h3>Record existing funds as income</h3><p class="mu">This moves an amount from the opening balance to dated income. Your wallet balance will stay the same.</p><form data-f="reclassifyopening" class="stack"><input type="hidden" name="id" value="${id}">${field('Amount',`<input name="amount" type="number" inputmode="decimal" min="0.01" max="${w.opening_balance}" step="0.01" value="${w.opening_balance}" required>`)}${field('Income category',`<select name="category">${CATS.income.map(c=>`<option>${esc(c)}</option>`).join('')}</select>`)}${field('Income source','<input name="source" maxlength="100" placeholder="e.g. Monthly salary, savings" required>')}${field('Date received',`<input name="date" type="date" value="${today()}" required>`)}${members.length?field('Responsible family member',`<select name="responsible_id">${members.map(m=>`<option value="${m.id}" ${m.id===S.me.id?'selected':''}>${esc(m.name)}</option>`).join('')}</select>`):''}${field('Notes (optional)','<input name="note" maxlength="100">')}<div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn">Record income</button></div></form>`);
  },
  async adjusthistory(id) { const rows=await api(`wallets/${id}/adjustments`); const h=rows.length?`<div class="card list">${rows.map(x=>`<div class="item"><span class="grow"><b>${esc(x.reason)}</b><small>${fdate(x.date)} · ${esc(x.member)}</small></span><span class="amt">${x.amount>=0?'+':''}${peso(x.amount)}</span></div>`).join('')}</div>`:empty('🧾','No adjustments yet','Corrections will be listed here.'); sheet(`<h3>Adjustment history</h3>${h}`); },
  async delwallet(id) { if (!await ask('Archive this wallet?', 'It will disappear from active wallets. Its balance and transaction links will remain in your history.', 'Archive', 1)) return; await api(`wallets/${id}`, 'DELETE'); toast('Wallet archived'); back(); },
  async delbudget(id) { if (!await ask('Remove this budget?', 'Your transactions stay; only the monthly limit is removed.', 'Remove', 1)) return; await api(`budgets/${id}`, 'DELETE'); toast('Budget removed'); render(); },
  fund(id) {
    const g = S.goals.find(x => x.id == id), remaining = Math.max(0, g.remaining ?? g.target - g.saved);
    if (!remaining) return toast('This savings goal is already complete', 1);
    sheet(`<h3>Add to ${esc(g.name)}</h3><p class="mu">${peso(g.saved)} saved of ${peso(g.target)} · ${peso(remaining)} remaining</p><form data-f="fund" class="stack"><input type="hidden" name="id" value="${id}"><label class="amount"><span>₱</span><input name="amount" type="number" inputmode="decimal" step="0.01" min="0.01" max="${remaining}" placeholder="0" aria-label="Amount" required></label><div class="chips">${[100, 500, 1000, 5000].filter(v => v <= remaining).map(v => `<button type="button" class="chip" data-act="quick" data-id="${v}">+${peso(v)}</button>`).join('')}</div>${field('Note', '<input name="note" maxlength="200" placeholder="Optional">')}<div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn">Add savings</button></div></form>`);
  },
  async goalhistory(id) {
    const g = await api(`goals/${id}`);
    const rows = g.contributions.length ? g.contributions.map(c => `<div class="item"><span class="ico">${I.target}</span><span class="grow"><b>${esc(c.member)}</b><small>${lbl(c.date)}${c.note ? ` · ${esc(c.note)}` : ''}</small></span><span class="amt">${peso(c.amount)}</span></div>`).join('') : empty('🎯', 'No contributions yet', 'Contributions will appear here as family members add to this goal.');
    sheet(`<h3>${esc(g.name)}</h3><p class="mu">${peso(g.saved)} saved of ${peso(g.target)} · ${peso(g.remaining)} remaining</p><div class="card list">${rows}</div><button class="btn ghost" data-close>Close</button>`);
  },
  quick(v, el) { const i = el.closest('form').amount; i.value = (+i.value || 0) + +v; },
  async removemember(id) { const m = S.me.family.members.find(x => x.id == id); if (!await ask(`Remove ${esc(m.name)}?`, 'They will lose access to your family. Their past transactions stay in your history.', 'Remove', 1)) return; await api(`family/members/${id}`, 'DELETE'); await loadMe(); toast(`${m.name} was removed`); render(); },
  async copylink(id) { await copy(S.me.family.invites.find(i => i.id == id).link); },
  copyfield() { copy(document.getElementById('lnk').value); },
  async sharelink() { try { await navigator.share({ title: 'Join our family on Gastos', url: document.getElementById('lnk').value }); } catch { } },
  async resend(id) { const i = S.me.family.invites.find(x => x.id == id), r = await api(`invitations/${id}/resend`, 'POST'); await loadMe(); await render(); r.delivery === 'sent' ? toast('Invitation re-sent') : showLink(r.link, i.email); },
  async revoke(id) { if (!await ask('Cancel this invitation?', 'The link will stop working.', 'Cancel invite', 1)) return; await api(`invitations/${id}/revoke`, 'POST'); await loadMe(); toast('Invitation cancelled'); render(); },
  async rmavatar() { await api('profile', 'PUT', { avatar_data: '' }); await loadMe(); toast('Photo removed'); render(); },
  begincheckout(_,el) { S.checkoutPeriod=el.dataset.period||'monthly'; S.checkoutAction=el.dataset.action||'purchase'; go('checkout'); },
  async ['cancel-subscription']() {
    const s=await api('subscriptions/status'), until=s.expires_at?fdate(s.expires_at):'now';
    if(!await ask('Cancel family Premium?',`Your ${s.period||'current'} subscription stays active through ${until}. After that, Premium-only features will be restricted and Free-plan limits apply. Existing wallets, members, budgets, goals, and transactions stay in your family. No demo refund is issued.`,'Cancel renewal',1))return;
    await api('subscriptions/cancel','POST');await loadMe();toast('Subscription canceled; access remains until expiration');render();
  },
  async ['cancel-demo-payment'](id) { const r=await api(`subscriptions/payments/${id}/process`,'POST',{outcome:'cancelled'});S.paymentResult=r.payment;toast('Demo payment canceled. Premium was not activated.',1);render(); },
  ['retry-payment'](_,el) { S.checkoutPeriod=el.dataset.period||'monthly';S.checkoutAction='purchase';go('checkout'); },
  ['check-payment-status']() { if(!S.paymentSubscriptionId)return toast('No payment is waiting to be verified.',1);render(); },
  async viewsubscriptionreceipt(id) { const p=await api(`subscriptions/payments/${id}`);sheet(`<div class="receipt-head"><img src="/logo.svg" alt=""><span><b>Gastos</b><small>Subscription receipt</small></span></div>${p.demo_notice?`<div class="demo-banner"><b>${esc(p.demo_notice)}</b></div>`:''}<div class="card list"><div class="item"><span class="grow"><b>${esc(p.family)}</b><small>Family account</small></span></div><div class="item"><span class="grow"><b>Family Premium · ${esc(p.period)}</b><small>${p.start_date?`${fdate(p.start_date)} – ${fdate(p.expires_at)}`:'Subscription period pending'}</small></span></div><div class="item"><span class="grow"><b>${esc(methodName(p.payment_method))}</b><small>${p.paid_at?fdate(p.paid_at.slice(0,10)):fdate(p.created_at.slice(0,10))}</small></span><b>${peso(p.amount)}</b></div><div class="item"><span class="grow"><small>Reference</small><b>${esc(p.reference)}</b></span><span class="badge ${p.status==='succeeded'?'ok':'warn'}">${esc(p.status)}</span></div></div><button class="btn ghost" data-close>Close</button>`); },
  async approve(id) { await api(`transactions/${id}/approve`, 'POST'); toast('Expense approved'); render(); },
  async reject(id) { if (!await ask('Reject this expense?', 'It won\'t count in your family\'s totals. The member can edit it and send it again.', 'Reject', 1)) return; await api(`transactions/${id}/reject`, 'POST'); toast('Expense rejected'); render(); },
  async receipt(id) { const t = await api(`transactions/${id}`); sheet(`<h3>Receipt</h3><p class="mu">${esc(t.note || t.category)} · ${peso(t.amount)}</p><img class="rimg full" src="${esc(t.receipt_data)}" alt="Receipt photo"><button class="btn ghost" data-close>Close</button>`); },
  rmreceipt(_, el) { setReceipt(el.closest('form'), ''); },
  async export() { const b = await api('export'), l = document.createElement('a'); l.href = URL.createObjectURL(b); l.download = `gastos-${today()}.csv`; l.click(); toast('Export downloaded'); },
};

/* ---------- Event wiring ---------- */
document.addEventListener('click', async e => {
  const scrollLink = e.target.closest('[data-scroll]');
  if (scrollLink) {
    document.getElementById(scrollLink.dataset.scroll)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    return;
  }
  const el = e.target.closest('[data-go],[data-back],[data-act],[data-tab],[data-filter]'); if (!el) return;
  try {
    if (el.dataset.k) S.k = el.dataset.k;
    if (el.dataset.wk) S.wk = el.dataset.wk;
    if (el.dataset.wid) S.wid = el.dataset.wid;
    if (el.dataset.go === 'addtx') S.w = el.dataset.w || null;
    if (el.dataset.plan) S.plan = el.dataset.plan;
    if (el.dataset.filter) { S.filter = el.dataset.filter; render(); }
    else if (el.dataset.go) {
      if (el.dataset.id) S.id = el.dataset.id;
      if (innerWidth >= 900 && ['addbill','editbill','addgoal'].includes(el.dataset.go)) {
        const v = await V[el.dataset.go]();
        const form = el.dataset.go === 'addgoal'
          ? `<form data-f="addgoal" class="stack">${field('Goal name','<input name="name" maxlength="120" placeholder="e.g. Emergency fund" required>')}${field('Target amount',money('target','','min="1"'))}<div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn lg">Create goal</button></div></form>`
          : v.html.replace(/<button class="btn lg">(Add bill|Save changes)<\/button>/, '<div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn lg">$1</button></div>');
        sheet(`<h3>${v.title}</h3>${form}`);
      } else go(el.dataset.go);
    }
    else if (el.dataset.tab) tab(el.dataset.tab);
    else if (el.hasAttribute('data-back')) back();
    else await A[el.dataset.act](el.dataset.id, el);
  } catch (x) { toast(x.message, 1); }
});
document.addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, b = e.submitter || f.querySelector('button:not([type=button])');
  if (b) { b.disabled = true; b.classList.add('busy'); }
  try { await F[f.dataset.f](Object.fromEntries(new FormData(f)), f); } catch (x) { toast(x.message, 1); }
  finally { if (b) { b.disabled = false; b.classList.remove('busy'); } }
});
document.addEventListener('change', e => {
  const t = e.target;
  if(t.matches('[data-income-wallet]')){syncKindPanels(t.form,'income');return;}
  if(t.matches('[data-wallet-funding]')){syncWalletFunding(t.form,t.value);return;}
  if (t.matches('[name=payment_method]')) { const box=document.querySelector('[data-live-card]'); if(box){box.hidden=t.value!=='card';box.querySelectorAll('input').forEach(i=>i.required=t.value==='card');} return; }
  if (t.matches('[data-tx-from]')) { S.txFrom=t.value; render(); return; }
  if (t.matches('[data-tx-to]')) { S.txTo=t.value; render(); return; }
  if (t.matches('[data-tx-member]')) { S.txMember=t.value; render(); return; }
  if (t.matches('[data-tx-category]')) { S.txCategory=t.value; render(); return; }
  if (t.matches('[data-tx-wallet]')) { S.txWallet=t.value; render(); return; }
  if (t.matches('[data-tx-status]')) { S.txStatus=t.value; render(); return; }
  if (t.matches('[data-request-type]')) { const limit=t.value==='limit'; document.querySelector('[data-request-allocation]').hidden=!limit; document.querySelector('[data-request-wallet]').hidden=limit; const wallet=document.querySelector('[name=target_wallet_id]'), allocation=document.querySelector('[name=allocation_id]'); if(wallet)wallet.required=!limit; if(allocation)allocation.required=limit; return; }
  if (t.matches('[data-report-month]')) { S.reportMonth=+t.value; if(S.view==='home')S.reportPeriod='month_year'; render(); return; }
  if (t.matches('[data-report-year]')) { S.reportYear=+t.value; if(S.view==='home')S.reportPeriod='month_year'; render(); return; }
  if (t.matches('[data-report-period]')) { S.reportPeriod=t.value; if(t.value==='custom'){S.reportFrom=S.reportFrom||new Date(new Date().getFullYear(),new Date().getMonth(),1).toISOString().slice(0,10);S.reportTo=S.reportTo||today();} render(); return; }
  if (t.matches('[data-member-month]')) { S.memberMonth=+t.value; render(); return; }
  if (t.matches('[data-member-year]')) { S.memberYear=+t.value; render(); return; }
  if (t.matches('[data-member-role]')) {
    const oldRole = t.dataset.currentRole, member = S.me?.family?.members.find(m => String(m.id) === t.dataset.id);
    t.disabled = true;
    api(`family/members/${encodeURIComponent(t.dataset.id)}/role`, 'PUT', { role: t.value })
      .then(async () => { await loadMe(); toast(`${member?.name || 'Member'} is now ${t.value}`); render(); })
      .catch(x => { t.value = oldRole; toast(x.message, 1); })
      .finally(() => { t.disabled = false; });
    return;
  }
  if (t.name === 'kind' && t.form?.dataset.f === 'savetx') { S.k=t.value; document.getElementById('catchips').innerHTML = catChips(t.value); syncKindPanels(t.form,t.value); }
  if (t.name === 'card_type' && t.form?.dataset.f === 'savewallet') { t.form.querySelector('.only-credit').hidden = t.value !== 'credit'; syncWalletCardType(t.form,t.value); }
  if (t.matches('[data-avatar]') && t.files[0]) pickAvatar(t.files[0]).catch(x => toast(x.message, 1));
  if (t.matches('[data-receipt]') && t.files[0]) scanReceipt(t.files[0], t.form).catch(x => toast(x.message, 1));
});
document.addEventListener('input', e => { if (e.target.matches('[data-search]')) { S.q = e.target.value; document.getElementById('txlist').innerHTML = txList(); } });
document.addEventListener('change', e => {
  const t=e.target;
  if(t.matches('[data-report-from]'))S.reportFrom=t.value;
  else if(t.matches('[data-report-to]'))S.reportTo=t.value;
  else return;
  if(S.reportFrom&&S.reportTo&&S.reportFrom<=S.reportTo)render();
  else if(S.reportFrom&&S.reportTo)toast('The start date must be before the end date.',1);
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeSheet(); });

(async () => {
  const q = new URLSearchParams(location.search);
  S.invite = q.get('invite'); S.reset = q.get('reset');
  S.paymentReceiptId=q.get('payment_receipt'); S.paymentId=q.get('demo_payment');
  S.paymentSubscriptionId=q.get('payment');
  if (S.invite || S.reset || S.paymentReceiptId || S.paymentId || S.paymentSubscriptionId) history.replaceState(null, '', location.pathname);
  if (S.invite) { try { S.inviteInfo = await api(`invitations/${encodeURIComponent(S.invite)}`); } catch (e) { S.invite = null; toast(e.message, 1); } }
  if (S.reset) { S.view = 'reset'; return render(); }
  if (localStorage.t) { try { await loadMe(); S.stack=[]; S.view=S.paymentReceiptId?'paymentSuccess':S.paymentId?'demoPayment':S.paymentSubscriptionId?'paymentResult':S.me.family?'home':'family'; if(S.paymentReceiptId||S.paymentId||S.paymentSubscriptionId)history.replaceState(null,'',location.pathname); render(); return; } catch (e) { } }
  if (S.inviteInfo) S.view = 'join';
  render();
})();
