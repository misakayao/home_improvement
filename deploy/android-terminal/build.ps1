$ErrorActionPreference='Stop'
$root=(Resolve-Path "$PSScriptRoot/../..").Path
$tools="$root/verification/android-terminal-v1/tools";$bt="$tools/android-15";$jar="$tools/android-35/android.jar";$out="$root/verification/android-terminal-v1/build"
New-Item -ItemType Directory -Force "$out/classes","$out/dex" | Out-Null
$src=Get-ChildItem "$PSScriptRoot/src" -Recurse -Filter *.java | ForEach-Object FullName
& javac -encoding UTF-8 -source 8 -target 8 -classpath $jar -d "$out/classes" $src
if($LASTEXITCODE){throw 'javac failed'}
$classes=Get-ChildItem "$out/classes" -Recurse -Filter *.class | ForEach-Object FullName
& "$bt/d8.bat" --lib $jar --min-api 23 --output "$out/dex" $classes
if($LASTEXITCODE){throw 'd8 failed'}
& "$bt/aapt.exe" package -f -M "$PSScriptRoot/AndroidManifest.xml" -I $jar -S "$PSScriptRoot/res" -A "$PSScriptRoot/assets" -F "$out/unsigned.apk"
if($LASTEXITCODE){throw 'aapt failed'}
Push-Location "$out/dex"
& "$bt/aapt.exe" add "$out/unsigned.apk" classes.dex
Pop-Location
& "$bt/zipalign.exe" -f 4 "$out/unsigned.apk" "$out/aligned.apk"
if(!(Test-Path "$out/test.keystore")){& keytool -genkeypair -keystore "$out/test.keystore" -storepass family-test-only -keypass family-test-only -alias family -keyalg RSA -keysize 2048 -validity 3650 -dname 'CN=Family Terminal Local Test' | Out-Null}
& "$bt/apksigner.bat" sign --ks "$out/test.keystore" --ks-pass pass:family-test-only --key-pass pass:family-test-only --out "$PSScriptRoot/family-terminal-test.apk" "$out/aligned.apk"
if($LASTEXITCODE){throw 'sign failed'}
& "$bt/apksigner.bat" verify --verbose "$PSScriptRoot/family-terminal-test.apk"
if($LASTEXITCODE){throw 'verify failed'}
Write-Output 'BUILD_AND_SIGNATURE=PASS'
