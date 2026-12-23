# Tom Select 2.7.0

Vendored from the [`tom-select`](https://www.npmjs.com/package/tom-select) npm package
(https://github.com/orchidjs/tom-select), under the Apache 2.0 license in `LICENSE`.

To update, download the new release with `npm pack tom-select` and copy these over:

- `dist/js/tom-select.complete.min.js` and its `.map`
- `dist/css/tom-select.min.css` and its `.map`
- `LICENSE`

The source maps are needed: `collectstatic` fails if a file points to a missing one.
Change the version at the top of this file too.
