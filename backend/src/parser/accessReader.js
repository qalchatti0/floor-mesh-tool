// ---------------------------------------------------------------------------
// accessReader.js  -  open an ETABS .accdb export and return plain rows.
//
// WHY A PURE-JS READER (mdb-reader) AND NOT AN ODBC DRIVER
//   An ODBC driver means installing the Microsoft Access Database Engine on
//   every machine, including the Render server (Linux, where it does not
//   exist). mdb-reader reads the file format directly from a Buffer, so the
//   same code runs on Windows, on Linux, and inside a test.
//
// IN : buffer   the uploaded file's bytes (multer gives us this)
// OUT: { "Floor Object Connectivity": [ {col: value, ...}, ... ], ... }
//      only the tables the parser needs; a missing table is an empty array,
//      and buildFloors() turns "empty" into a named error.
//
// ANALOGY (VBA): this is the routine that opens the workbook and copies each
// sheet's UsedRange into an array before any logic runs. Nothing here knows
// what a floor is.
// ---------------------------------------------------------------------------
import MDBReaderModule from 'mdb-reader'

// mdb-reader ships as CommonJS; under ESM the class can arrive as .default.
const MDBReader = MDBReaderModule.default || MDBReaderModule

export const NEEDED_TABLES = [
  'Story Definitions',
  'Point Object Connectivity',
  'Floor Object Connectivity',
  'Wall Object Connectivity',
  'Column Object Connectivity',
  'Beam Object Connectivity',
  'Area Assignments - Section Properties',
  'Area Assignments - Summary',
  'Area Load Assignments - Uniform',
  'Slab Property Definitions',
  'Frame Assignments - Section Properties',
]

export function readAccessTables(buffer) {
  let reader
  try {
    reader = new MDBReader(buffer)
  } catch (e) {
    const err = new Error('Not a readable Access (.accdb/.mdb) file: ' + e.message)
    err.status = 400
    throw err
  }
  const present = new Set(reader.getTableNames())
  const out = {}
  for (const name of NEEDED_TABLES) {
    out[name] = present.has(name) ? reader.getTable(name).getData() : []
  }
  return out
}
