$ErrorActionPreference = 'Stop'
$converterRoot = $PSScriptRoot
$compilerPath = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (!(Test-Path -LiteralPath $compilerPath)) { throw '.NET Framework 4.x compiler not found.' }
$converterBuild = Join-Path $converterRoot 'build'
New-Item -ItemType Directory -Force -Path $converterBuild | Out-Null
$compilerArgs = @('/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/utf8output',
    '/r:System.dll', '/r:System.Core.dll', '/r:System.Drawing.dll', '/r:System.Windows.Forms.dll',
    '/r:System.Net.Http.dll', '/r:System.Web.Extensions.dll', '/r:System.Security.dll', '/r:Microsoft.CSharp.dll',
    ('/resource:' + (Join-Path $converterRoot 'illustrator.jsx') + ',illustrator.jsx'),
    ('/win32manifest:' + (Join-Path $converterRoot 'app.manifest')),
    ('/win32icon:' + (Join-Path $converterRoot 'app.ico')),
    ('/out:' + (Join-Path $converterBuild 'AI-Print-Converter.exe')),
    (Join-Path $converterRoot 'Program.cs'),
    (Join-Path $converterRoot 'Interface.cs'))
& $compilerPath @compilerArgs
if ($LASTEXITCODE -ne 0) { throw 'Converter build failed.' }
Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $converterBuild 'AI-Print-Converter.exe')
