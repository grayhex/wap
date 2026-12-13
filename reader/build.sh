#!/bin/sh
# Run from the project root. No JDK or compiler is needed on the server.
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fetch() {
  curl -fsSL "https://repo.maven.apache.org/maven2/$1.jar" -o "$work/$2.jar"
  echo "$3  $work/$2.jar" | sha256sum -c -
}
fetch org/eclipse/jdt/core/compiler/ecj/4.6.1/ecj-4.6.1 ecj 9cddda75f4a1b4469e73f44e7b61a3e897d0f657df4797f9106ffe88c4eeade0
fetch net/sf/proguard/proguard-base/6.2.2/proguard-base-6.2.2 proguard 7587a3a415d6aea1946f597f4babe710a245f085bac4dc5e7cda653acfc39b03
fetch org/microemu/cldcapi11/2.0.4/cldcapi11-2.0.4 cldc f86f41bfb4097e4bd9cdfeca528960f6977cbda0f5785342adef9909a6a3baef
fetch org/microemu/midpapi20/2.0.4/midpapi20-2.0.4 midp b7f6ed5e0344c7000643ecc114e6edff3587e8e77face546af0e12ffd6dbe826
api=$work/cldc.jar:$work/midp.jar
java -jar "$work/ecj.jar" -encoding UTF-8 -1.3 -target 1.1 -bootclasspath "$api" -d "$work/classes" reader/src/mdreader/*.java
java -jar "$work/proguard.jar" -injars "$work/classes" -outjars "$work/out.jar" -libraryjars "$api" -microedition -dontshrink -dontoptimize -dontobfuscate
python3 - "$work/out.jar" <<'PY'
from sys import argv
from zipfile import ZipFile, ZipInfo
with ZipFile(argv[1]) as src, ZipFile('reader/classes.zip','w') as dest:
    for name in sorted(src.namelist()):
        if name.endswith('.class'):
            dest.writestr(ZipInfo(name),src.read(name))
PY
