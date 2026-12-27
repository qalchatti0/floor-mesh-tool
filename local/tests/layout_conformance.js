// Kit conformance on the served page (run by tests/test_layout.py):
//   node layout_conformance.js <url> <kit folder>     the server answers /api/pick with a meshed project (WDT_PICK)
const path = require('path');
const {chromium} = require('playwright');
const [url, kit] = process.argv.slice(2);
const conf = require(process.env.MT_CONF || path.join(kit, 'verify', 'conformance.js'));
(async () => {
  const b = await chromium.launch({channel: 'chrome'});
  const p = await b.newPage({viewport: {width: 1280, height: 800}});
  const errors = [];
  p.on('pageerror', e => errors.push(String(e)));
  const fresh = async () => {
    await p.goto(url); await p.waitForSelector('body[data-ready]');
    await p.keyboard.press('Control+o'); await p.waitForFunction('MT.run && MT.run.status === "SUCCEEDED"');
  };
  const lines = [];
  await fresh();
  const keys = ['v', 'a', 'm', 'l', 'e', 'x', 'j', 'o', 'd', 'c'];
  lines.push(...await conf(p, {
    r65: {tool: 'Floor Mesh Tool', panel: '#mtSide', verdict: '#mtHead .verdict', main: '#mtS_target_size', folds: '.sh.fold', all: '#mtHead [data-act=expand]'},
    r57: {stacks: ['#mtSide [data-sec=settings] .sb'], rows: ':scope > .rw', right: true},
  }));
  await fresh(); await p.keyboard.press('Alt+d'); await p.keyboard.press('a'); await p.selectOption('#mtOpt_target', 'value');
  lines.push(...await conf(p, {r57: {stacks: ['#mtOpts'], rows: ':scope > .rw', right: true}}));
  lines.push(...await conf(p, {
    r56: {bar: '#mtCmdRow', clicks: ['#cmd-align', '#cmd-split', '#cmd-merge', '#cmd-select', '#cmd-move', '#cmd-line', '#cmd-delline', '#cmd-even', '#cmd-delete', '#cmd-copy']},
  }));
  // rule 62 once per tab (the kit cannot take views that are functions together with its spot search)
  for (const tab of ['Alt+a', 'Alt+d']) {
    await fresh(); await p.keyboard.press(tab);
    lines.push(...await conf(p, {r62: {tool: 'Floor Mesh Tool ' + tab, bars: '#mtCmdRow', drawings: '#mtSvg'}}));
  }
  await fresh(); await p.keyboard.press('Alt+d');
  lines.push(...await conf(p, {
    r63: {tool: 'Floor Mesh Tool', drawings: '#mtSvg', min: 0,
      opens: keys.map(k => ({name: k.toUpperCase(), none: true, open: async () => { await p.keyboard.press(k); }, close: async () => { await p.keyboard.press('Escape'); await p.waitForTimeout(150); }}))},
  }));
  lines.forEach(l => console.log(l));
  errors.forEach(e => console.log('FAIL page error ' + e));
  console.log('DONE');
  await b.close();
})().catch(e => { console.log('FAIL run ' + e.stack); process.exit(1); });
