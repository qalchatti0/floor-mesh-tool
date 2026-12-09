import { collectFloorObjects, buildFloors, shoelaceArea } from '../src/parser/buildFloors.js'

// The minimum set of tables for one story with one square slab.
function tables() {
  const pts = [
    ['1', 0, 0], ['2', 1000, 0], ['3', 1000, 1000], ['4', 0, 1000], ['5', 500, 1000.0],
    ['10', 500, 500], ['11', 500, 500],            // column top (story S1) and bottom (story S0)
    ['20', 200, 200], ['21', 200, 600],            // wall corners at S1
    ['30', 600, 200], ['31', 606.5, 600],           // a skewed wall
  ]
  return {
    'Story Definitions': [{ Name: 'S1' }, { Name: 'S0' }],
    'Point Object Connectivity': pts.map(([u, x, y]) => ({ UniqueName: u, Story: u === '11' ? 'S0' : 'S1', X: x, Y: y, Z: u === '11' ? 0 : 120 })),
    // a 5-vertex slab spread over TWO rows - the format the August export lost
    'Floor Object Connectivity': [
      { 'Unique Name': 'F1', Story: 'S1', FloorBay: 'F1', UniquePt1: '1', UniquePt2: '2', UniquePt3: '3', UniquePt4: '5', Area: 1e6, Perimeter: 4000, Order: 1 },
      { 'Unique Name': 'F1', Story: null, UniquePt1: '4', Order: 2 },
    ],
    'Wall Object Connectivity': [
      { UniqueName: 'W1', Story: 'S1', WallBay: 'W1', UniquePt1: '20', UniquePt2: '21', UniquePt3: '99', UniquePt4: '98' },
      { UniqueName: 'W2', Story: 'S1', WallBay: 'W2', UniquePt1: '30', UniquePt2: '31', UniquePt3: '97', UniquePt4: '96' },
    ],
    'Column Object Connectivity': [{ 'Unique Name': 'C1', Story: 'S1', ColumnBay: 'C1', UniquePtI: '11', UniquePtJ: '10' }],
    'Beam Object Connectivity': [],
    'Area Assignments - Section Properties': [{ UniqueName: 'F1', 'Section Property': 'SLAB', 'Property Type': 'Slab' }],
    'Area Assignments - Summary': [],
    'Area Load Assignments - Uniform': [{ UniqueName: 'F1', 'Load Pattern': 'LIVE', Direction: 'Gravity', Load: 0.0003 }],
    'Slab Property Definitions': [{ Name: 'SLAB', 'Slab Thickness': 10, Material: '5 ksi' }],
    'Frame Assignments - Section Properties': [{ UniqueName: 'C1', 'Section Property': '24X24' }],
  }
}

test('a polygon spread over several rows is reassembled in order', () => {
  const m = collectFloorObjects(tables()['Floor Object Connectivity'])
  expect(m.get('F1').vertexUids).toEqual(['1', '2', '3', '5', '4'])
})

test('shoelace area of a unit square is 1', () => {
  expect(Math.abs(shoelaceArea([{ x: 0, y: 0 }, { x: 1, y: 0 }, { x: 1, y: 1 }, { x: 0, y: 1 }]))).toBe(1)
})

test('plan reduction: column -> 1 point, wall -> 2 points, skew rejected with a reason', () => {
  const { stories } = buildFloors(tables())
  const f = stories[0]
  expect(f.story_label).toBe('S1')
  expect(f.shells[0].vertices).toHaveLength(5)
  expect(f.plan_columns).toEqual([expect.objectContaining({ uid: 'C1', x: 500, y: 500, section: '24X24' })])
  expect(f.plan_segments).toEqual([expect.objectContaining({ uid: 'W1', kind: 'WALL', x1: 200, x2: 200 })])
  const skew = f.rejections.find((r) => r.uid === 'W2')
  expect(skew.reason).toMatch(/skewed - off axis by 6\.5000 in/)
  expect(f.shell_loads).toHaveLength(1)
})

test('missing core table gives a named file error, not a crash', () => {
  const t = tables()
  t['Floor Object Connectivity'] = []
  const { fileErrors } = buildFloors(t)
  expect(fileErrors[0]).toMatch(/Floor Object Connectivity/)
})
