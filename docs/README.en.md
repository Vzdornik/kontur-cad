# Kontur for KOMPAS-3D · 1.6.1

[1.6.1 pre-release](https://github.com/Vzdornik/kontur-cad/releases/tag/v1.6.1) for Windows x64 · [Русский](../README.md) · [MIT](../LICENSE)

Kontur combines repeatable CAD operations over [KompasMCP](https://github.com/SergeySklyarov/Kompas3D-MCP) with independent STEP and STL checks using CadQuery and Open CASCADE. If you already have the files, the geometry workflow runs locally without KOMPAS or an MCP server.

## New in 1.6.1

- [Product mapping](product.md) links STEP components, STL meshes and instances on 3MF build plates. One STL can represent two guides. The report helps you spot a missing second copy and preview inspection sections.
- The installer now downloads KompasMCP 0.25.0. Set `KONTUR_MCP_HOME` to the absolute path containing `current` and `config` to use an existing server, even when a private copy is present. In that case omit `-DownloadMcp`.
- `runOwned` now propagates a rejected task even when the reason is `undefined`, `null`, `false`, `0` or an empty string. Shutdown and release status remain available in `proof`.

All 65 automated tests passed. On KOMPAS-3D Home v24 we changed the selection in a remove-body feature, saved and reopened the part, then checked the STEP exports with CadQuery. The assembly test identified both planned collisions across seven positions.

Thanks to [MarkinAndreyA](https://github.com/MarkinAndreyA) for [the fix and regression test](https://github.com/Vzdornik/kontur-cad/pull/1) and [the compatibility report](https://github.com/Vzdornik/kontur-cad/issues/2).

## New in 1.5.2

[Toolpath checks](toolpath.md) now account for OrcaSlicer 2.5.2 rounding a support layer label of 0.5105 mm to a motion height of 0.511 mm. Kontur records both heights and still stops on sloped deposition or ambiguous layers. The report shows whether parsing finished, how many checks completed, and how far a stroke entered a keep-out window. An edge hit alone cannot establish that a gap has closed.

The reader completed 10 of 10 original test programs, up from 2 of 10 in 1.5.1. All 70 results matched an independent calculation, including three violations. [Release notes](https://github.com/Vzdornik/kontur-cad/releases/tag/v1.5.2) · [Download ZIP](https://github.com/Vzdornik/kontur-cad/releases/download/v1.5.2/kontur-cad-1.5.2.zip) · [SHA-256](https://github.com/Vzdornik/kontur-cad/releases/download/v1.5.2/SHA256SUMS.txt)

## Assembly example

[Assembly composition](composition.md) turns a verified flat assembly and a user-defined parts map into make, print and purchase lists. If two components form one print, Kontur checks the merged body against the print STEP, including its orientation.

## Quick start

Verify the ZIP checksum and extract to a fresh short path. In PowerShell at the repository root, use Node.js 24 x64 and Python 3.12 x64 with pip and venv.

~~~powershell
.\kit\install.ps1 -GeometryOnly -Download
node kit/kontur.mjs demo demo-01
Invoke-Item demo-01/shifted/report.html
Invoke-Item demo-01/compare/report.html
~~~

Both synthetic plates have the same size and volume. The second hole moves from X64 to X65 mm. Expected codes are 0, 1, 1 for the reference, the shifted part, and the difference check. The demo itself returns 0. Use a new output directory for each run.

Run **node kit/kontur.mjs list** to see all ten tools. The local reports and most help text are in Russian. [Examples and input formats](checks.md). Exit codes are 0 for pass within scope, 1 for finding, 2 for incomplete evidence and 3 for error. Motion and surface checks are sampled. Physical performance, print fit and continuous clearance require additional validation.

## CAD integration

The CAD workflow also needs KOMPAS-3D v24 Home with COM API5 and .NET Runtime 10 x64. The installer can fetch a private KompasMCP 0.25.0 instance. External 0.24.0 and 0.21.1 are also supported.

~~~powershell
.\kit\install.ps1 -Download -DownloadMcp
.\kit\doctor.ps1
node kit/new-project.mjs ../kontur-demo
node ../kontur-demo/check.mjs
~~~

This smoke test does not launch CAD. The generated project pins the kit by SHA-256 and exports runTool from kontur.mjs. [CAD guide](../kit/README.md). This is a release candidate. Independent testing on a second PC is pending. The MIT license covers Kontur code. Third-party software retains its own terms.
