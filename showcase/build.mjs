import { build } from 'esbuild';
import { mkdir, readFile, writeFile } from 'node:fs/promises';

const options={bundle:true,write:false,minify:true,legalComments:'none',target:'es2020'};
const [js,css,template,license]=await Promise.all([
  // Escape multiline shader strings so the standalone HTML is stable across Git line endings.
  build({...options,entryPoints:['planner.js'],format:'iife',supported:{'template-literal':false}}),
  build({...options,entryPoints:['planner.css']}),
  readFile('index.html','utf8'),
  readFile('node_modules/three/LICENSE','utf8')
]);
const page=template.replace('<!-- STYLE -->',()=>'<style>'+css.outputFiles[0].text+'</style>')
  .replace('<!-- SCRIPT -->',()=>'<script>'+js.outputFiles[0].text.replace(/<\/script/gi,'<\\/script')+'</script>');
await mkdir('dist',{recursive:true});
await writeFile('dist/index.html',page+'\n<!--\nThree.js including OrbitControls and BufferGeometryUtils\n'+license+'-->\n');
await writeFile('dist/THREE-LICENSE.txt',license);
console.log('Wrote a self-contained dist/index.html ('+Buffer.byteLength(page)+' bytes) and Three.js license.');
