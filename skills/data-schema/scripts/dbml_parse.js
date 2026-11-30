// Parse one DBML file with the DBML parser package and print one JSON line.
// data_schema.py runs it as: npx -y -p @dbml/core@<version> -c "node dbml_parse.js <file>"
// npx puts the package's bin folder on PATH, so the package is found next to that folder.
// Output: {"ok": true, "version": ..., "model": ...}, {"ok": false, "loaded": true, "errors": [{message, line}]},
// or {"ok": false, "loaded": false} when the package cannot be found.
const fs = require('fs');
const path = require('path');

const bins = (process.env.PATH || '').split(path.delimiter).filter(d => d.endsWith(path.join('node_modules', '.bin')));
let core = null;
for (const bin of bins) {
  try {
    core = require(path.join(path.dirname(bin), '@dbml', 'core'));
    break;
  } catch (e) {
    // not in this folder
  }
}
if (!core) {
  process.stdout.write(JSON.stringify({ok: false, loaded: false}) + '\n');
  process.exit(0);
}
const text = fs.readFileSync(process.argv[2], 'utf8');
try {
  const database = (new core.Parser()).parse(text, 'dbmlv2');
  const model = JSON.parse(core.ModelExporter.export(database, 'json', false));
  process.stdout.write(JSON.stringify({ok: true, version: core.VERSION, model: model}) + '\n');
} catch (e) {
  const diags = e && Array.isArray(e.diags) ? e.diags : [e];
  const errors = diags.map(d => ({
    message: String((d && d.message) || d),
    line: d && d.location && d.location.start ? d.location.start.line : null,
  }));
  process.stdout.write(JSON.stringify({ok: false, loaded: true, version: core.VERSION, errors: errors}) + '\n');
}
