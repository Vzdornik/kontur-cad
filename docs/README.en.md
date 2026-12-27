# Kontur for KOMPAS-3D · 1.0.0-rc.4

[Download RC4 for Windows x64](https://github.com/Vzdornik/kontur-cad/releases/download/v1.0.0-rc.4/kontur-cad-1.0.0-rc.4.zip) · [Release notes and SHA-256](https://github.com/Vzdornik/kontur-cad/releases/tag/v1.0.0-rc.4) · [Русский](../README.md) · [MIT](../LICENSE)

Kontur combines repeatable CAD operations over [KompasMCP](https://github.com/SergeySklyarov/Kompas3D-MCP) with independent STEP and STL checks using CadQuery and Open CASCADE. If you already have the files, the geometry workflow runs locally without KOMPAS or an MCP server.

**RC4 fixes failure reporting.** The client checks individual scenario steps and blocks subsequent writes on the affected channel after a failure. You can still query the failed operation. A successful rollback leaves the original command marked as failed. Tests with KOMPAS-3D v24 Home and KompasMCP 0.24.0 covered both partial changes and checkpoint recovery. [Regression tests](../tests/refusals.test.mjs)

## Quick start

Verify the ZIP checksum and extract to a fresh short path. In PowerShell at the repository root, use Node.js 24 x64 and Python 3.12 x64 with pip and venv.

~~~powershell
.\kit\install.ps1 -GeometryOnly -Download
node kit/kontur.mjs demo demo-01
Invoke-Item demo-01/shifted/report.html
Invoke-Item demo-01/compare/report.html
~~~

Both synthetic plates have the same size and volume. The second hole moves from X64 to X65 mm. Expected codes are 0, 1, 1 for the reference, the shifted part, and the difference check. The demo itself returns 0. Use a new output directory for each run.

Run **node kit/kontur.mjs list** to see all eight tools. The local reports and most help text are in Russian. [Examples and input formats](checks.md). Exit codes are 0 for pass within scope, 1 for finding, 2 for incomplete evidence and 3 for error. Motion and surface checks are sampled. Physical performance, print fit and continuous clearance require additional validation.

## CAD integration

The CAD workflow also needs KOMPAS-3D v24 Home with COM API5 and .NET Runtime 10 x64. The installer can fetch a private KompasMCP 0.24.0 instance. The existing external 0.21.1 adapter remains available.

~~~powershell
.\kit\install.ps1 -Download -DownloadMcp
.\kit\doctor.ps1
node kit/new-project.mjs ../kontur-demo
node ../kontur-demo/check.mjs
~~~

This smoke test does not launch CAD. The generated project pins the kit by SHA-256 and exports runTool from kontur.mjs. [CAD guide](../kit/README.md). This is a release candidate. Independent testing on a second PC is pending. The MIT license covers Kontur code. Third-party software retains its own terms.
