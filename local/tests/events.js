/* a day at the page, as events, with the state after each: for tests/test_drawn.py */
process.env.QUIET = '1'; const T = require(process.env.MESH_TEST || './mesh_test.js'), {Mesh, Doc} = require(process.env.MESH_JS || '../page/mesh.js');
const s = T.made(20, 16), doc = new Doc(s.floor, {ver:1}), out = []; const state = () => ({ver:doc.ver, drawn:doc.drawn, pos:doc.pos, out:doc.out, holes:doc.holes, mesh:doc.drawn ? doc.mesh.data() : null, unfinished:doc.drawn ? doc.unfinished().map(u => u.key).sort() : null});
doc.send = e => out.push({e:JSON.parse(JSON.stringify(e))}); doc.keep(1, Mesh.ofRun(doc.floor, s.run));
const did = () => { out[out.length - 1].s = JSON.parse(JSON.stringify(state())); }, fresh = () => Mesh.ofRun(doc.floor, s.run); let seed = 3; const R = () => (seed = seed * 16807 % 2147483647) / 2147483647, any = () => [R() * 2000, R() * 1600];
const some = n => { for(let k = 0; k < n; k++){ const m = doc.mesh, w = k % 5; const x = [...m.topo().e.values()].filter(q => q.f.length === 2), q = x[Math.floor(R() * x.length)];
  const r = w === 0 ? doc.deleteLine(m.trace(q.a, q.b)) : w === 1 ? doc.drawLine(any(), any()) : w === 2 ? doc.split(any(), true) : w === 3 ? doc.move('Move node', new Map([[q.a, m.slide(q.a, [m.at(q.a)[0] + 9, m.at(q.a)[1] - 7])]])) : doc.deleteFaces([q.f[0].id], k % 2 > 0); if(r) did(); } };
const back = by => { let r = doc.step(by); if(r.need != null){ doc.keep(r.need, fresh()); r = doc.step(by); } if(!r.none) did(); };
doc.deleteOut('col', ['C4_4', 'C8_4'], '2 columns'); did(); some(12); for(let i = 0; i < 4; i++) back(-1); back(1); back(1); some(4); doc.deleteOut('wall', ['W1'], '1 wall'); did();
doc.swap('Auto mesh', 2, false, fresh(), true); did(); some(6);                       /* a new run over a drawn mesh, drawn on again */
let r = doc.undoAuto(); did(); for(let i = 0; i < 3; i++) back(-1); for(let i = 0; i < 9; i++) back(1); some(3); for(let i = 0; i < 90; i++) back(-1); back(1); back(1); some(5);
console.log(JSON.stringify({run:s.run, floor:s.floor, out}));
