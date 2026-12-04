const select = (id) => document.getElementById(id);
let board = {requests: [], today: ''};

async function load() {
  const response = await fetch('/api/desk');
  if (!response.ok) throw new Error('Could not load the desk.');
  board = await response.json();
  render();
}

function category(row) {
  if (row.completed_at) return 'done';
  if (row.due && row.due < board.today) return 'overdue';
  return row.owner ? 'open' : row.decision;
}

function render() {
  const lists = board.requests;
  select('pending').textContent = lists.filter(r => r.decision === 'pending').length;
  select('open').textContent = lists.filter(r => r.owner && !r.completed_at).length;
  select('late').textContent = lists.filter(r => category(r) === 'overdue').length;
  const view = select('filter').value;
  const visible = lists.filter(r => view === 'all' || category(r) === view ||
    (view === 'open' && category(r) === 'overdue'));
  select('rows').replaceChildren(...visible.map(makeRow));
  if (!visible.length) select('rows').textContent = 'No requests in this view.';
}

function makeRow(row) {
  const fragment = select('row').content.cloneNode(true);
  const root = fragment.querySelector('article');
  root.dataset.id = row.id;
  const pick = (className) => root.querySelector('.' + className);
  const labels = {pending: 'Awaiting review', approved: 'Approved · task pending',
    declined: 'Declined', open: 'Assigned', overdue: 'Overdue', done: 'Completed'};
  const state = category(row);
  pick('person').textContent = '#' + row.id + ' · ' + row.name;
  pick('badge').textContent = labels[state];
  pick('badge').dataset.state = state;
  pick('contact').textContent = row.topic + ' · ' + row.email;
  pick('brief').textContent = row.summary;
  pick('approve').hidden = row.decision !== 'pending';
  for (const button of pick('approve').querySelectorAll('button')) {
    button.onclick = () => send(button, '/api/review/' + row.id,
      {decision: button.dataset.decision}, () => 'Review saved.');
  }
  const assignment = pick('assignment');
  assignment.hidden = !row.owner || Boolean(row.completed_at);
  assignment.elements.owner.value = row.owner || '';
  assignment.elements.due.value = row.due || '';
  assignment.onsubmit = (event) => {
    event.preventDefault();
    send(event.submitter, '/api/assign/' + row.id,
      Object.fromEntries(new FormData(assignment)), () => 'Assignment saved.');
  };
  pick('done').onclick = () => send(pick('done'), '/api/finish/' + row.id, {}, () => 'Follow-up completed.');
  if (row.completed_at) pick('task-note').textContent = 'Owner: ' + row.owner + ' · Due: ' + row.due;
  return fragment;
}

async function send(button, url, body, message) {
  button.disabled = true;
  try {
    const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Action failed.');
    select('feedback').textContent = message(result);
    await load();
  } catch (error) {
    select('feedback').textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

const refresh = () => load().catch(error => select('feedback').textContent = error.message);
select('refresh').onclick = refresh;
select('run').onclick = () => send(select('run'), '/api/run-followups', {}, result => result.created + ' follow-up task(s) created by n8n.');
select('filter').onchange = render;
refresh();
