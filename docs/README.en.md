# Kontur for KOMPAS-3D · 1.5.1

[1.5.1 pre-release](https://github.com/Vzdornik/kontur-cad/releases/tag/v1.5.1) for Windows x64 · [Русский](../README.md) · [MIT](../LICENSE)

Kontur combines repeatable CAD operations over [KompasMCP](https://github.com/SergeySklyarov/Kompas3D-MCP) with independent STEP and STL checks using CadQuery and Open CASCADE. If you already have the files, the geometry workflow runs locally without KOMPAS or an MCP server.

## New in 1.5.1

[Assembly composition](composition.md) turns a verified flat assembly and a user-defined parts map into make, print and purchase lists. If two components form one print, Kontur checks the merged body against the print STEP, including its orientation.

This release fixes false confirmations for null reference files and incorrectly typed fields in CAD records. Single MCP operations also honor failed nested verification checks. If you relied on these checks in 1.4.0, repeat them with your original evidence.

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

The CAD workflow also needs KOMPAS-3D v24 Home with COM API5 and .NET Runtime 10 x64. The installer can fetch a private KompasMCP 0.24.0 instance. The existing external 0.21.1 adapter remains available.

~~~powershell
.\kit\install.ps1 -Download -DownloadMcp
.\kit\doctor.ps1
node kit/new-project.mjs ../kontur-demo
node ../kontur-demo/check.mjs
~~~

This smoke test does not launch CAD. The generated project pins the kit by SHA-256 and exports runTool from kontur.mjs. [CAD guide](../kit/README.md). This is a release candidate. Independent testing on a second PC is pending. The MIT license covers Kontur code. Third-party software retains its own terms.
