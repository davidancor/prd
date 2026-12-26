// Run in a tab on https://app.openflowkit.com/#/home, using the browser DevTools console or browser automation JS eval.
// First start: python3 -I serve_one.py <absolute path of the .openflow.json> 43977, from this scripts folder
// The page fetches the file from localhost and hands it to the Import input. No 10 MB cap applies.
const PORT = 43977;
const NAME = 'REPLACE-WITH-FILE-NAME.openflow.json';
const blob = await (await fetch(`http://127.0.0.1:${PORT}/f.json`)).blob();
const input = document.querySelector('input[type=file]');
const transfer = new DataTransfer();
transfer.items.add(new File([blob], NAME, { type: 'application/json' }));
input.files = transfer.files;
input.dispatchEvent(new Event('change', { bubbles: true }));
blob.size
