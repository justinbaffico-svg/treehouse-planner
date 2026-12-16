# Treehouse Planner interactive sample

This standalone viewer uses a procedurally generated tree and an illustrative treehouse. It contains no photographs, scans, uploads, API requests, analytics, remote fonts or CDNs. It does not run reconstruction, check structural capacity or generate construction plans. A real project needs review by a structural engineer and an arborist.

## Build

From this directory, use Node.js 22 or newer with npm.

```sh
npm ci
npm run build
```

Open `dist/index.html` directly in a WebGL 2 browser, or serve the contents of `dist/` under any static path. The build inlines all runtime JavaScript and CSS. The two external navigation links need internet access. The viewer itself runs from a local file offline.

Drag to orbit, pinch or scroll to zoom, or focus the model and use the arrow keys, plus, minus and Home. Camera controls are separate from Reset design. Framing only temporarily hides floor boards, walls and roof. Uncheck it to restore the previous choices.

The renderer uses Three.js and its OrbitControls and BufferGeometryUtils modules under the MIT license. The build copies that license into the page and `dist/THREE-LICENSE.txt`. esbuild is a build-time dependency.
