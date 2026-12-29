# Kontur for KOMPAS-3D · 1.13.0

**[Windows x64 prerelease](https://github.com/Vzdornik/kontur-cad/releases/download/v1.13.0/kontur-cad-1.13.0.zip)** · [SHA-256](https://github.com/Vzdornik/kontur-cad/releases/download/v1.13.0/SHA256SUMS.txt) · [Source and builder](https://github.com/Vzdornik/kontur-cad/releases/download/v1.13.0/kontur-source-1.13.0.zip) · [Русский](../README.md) · [MIT](../LICENSE)

Kontur combines repeatable CAD operations over [KompasMCP](https://github.com/SergeySklyarov/Kompas3D-MCP) with independent STEP and STL checks using CadQuery and Open CASCADE. If you already have the files, the geometry workflow runs locally without KOMPAS or an MCP server.

[Product mapping](product.md) links STEP occurrences, STL files and 3MF placements. Inspect the section preview before using the exported probes.

[Offline STEP viewer](viewer.md) supports sections, exploded views, motion samples, revision comparison and illustrated assembly steps.

[Requirements](requirements.md) checks two STEP revisions against a pinned reference and shows regressions in the interactive viewer.

[Components](components.md) builds eight parametric nodes with an offline viewer and reusable STEP checks.

## Upgrading from 1.9.2

[Select requirements in 3D](capture.md), [check a revision against a plan](accept.md) and [inspect sliced files](slicer.md). For reproducible builds, download the source and builder asset and follow pack/README.md. The repository itself contains the ready-to-install kit.

> [!IMPORTANT]
> Recheck multi-solid clearances. A component fully embedded in material could appear to have positive clearance. Repeat critical checks for empty print windows, tolerance boundaries, STEP integrity and placement matrices. [Migration guide](architecture.md) · [Fixes](stability.md) · [Release notes](https://github.com/Vzdornik/kontur-cad/releases/tag/v1.13.0)

## Quick start

Verify the ZIP checksum and extract to a fresh short path. In PowerShell at the repository root, use Node.js 24 x64 and Python 3.12 x64 with pip and venv.

~~~powershell
.\kit\install.ps1 -GeometryOnly -Download
node kit/kontur.mjs demo demo-01
Invoke-Item demo-01/shifted/report.html
Invoke-Item demo-01/compare/report.html
~~~

Both synthetic plates have the same size and volume. The second hole moves from X64 to X65 mm. Expected codes are 0, 1, 1 for the reference, the shifted part, and the difference check. The demo itself returns 0. Use a new output directory for each run.

[Strict checks](acceptance.md) verify inputs and outcomes. Use stepdiff --json-only for numerical results and require_all to check the scope of a group motion.

Run **node kit/kontur.mjs list** to see all seventeen tools. Use [slicer](slicer.md) to review layers or inspect a 3MF archive without running printer macros. The local reports and most help text are in Russian. [Examples and input formats](checks.md). Exit codes are 0 for pass within scope, 1 for finding, 2 for incomplete evidence and 3 for error. Motion and surface checks are sampled. Physical performance, print fit and continuous clearance require additional validation.

## CAD integration

The CAD workflow also needs KOMPAS-3D v24 Home with COM API5 and .NET Runtime 10 x64. The installer can fetch a private KompasMCP 0.25.0 instance. KONTUR_MCP_HOME overrides the private installation. External 0.24.0 and 0.21.1 are still supported. Rejected tasks now fail even when the rejection reason is falsy.

~~~powershell
.\kit\install.ps1 -Download -DownloadMcp
.\kit\doctor.ps1
node kit/new-project.mjs ../kontur-demo
node ../kontur-demo/check.mjs
~~~

This smoke test does not launch CAD. The generated project pins the kit by SHA-256 and exports runTool from kontur.mjs. [CAD guide](../kit/README.md). This is a prerelease. Independent testing on a second PC is pending. The MIT license covers Kontur code. Third-party software retains its own terms.
