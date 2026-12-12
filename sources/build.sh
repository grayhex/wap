#!/bin/sh
set -eu
t=$(mktemp -d)
fetch() {
 curl -fsSL "https://repo.maven.apache.org/maven2/$1.jar" -o "$t/$2.jar"
}
fetch org/eclipse/jdt/core/compiler/ecj/4.6.1/ecj-4.6.1 ecj
fetch net/sf/proguard/proguard-base/6.2.2/proguard-base-6.2.2 proguard
for a in cldcapi11 midpapi20; do fetch org/microemu/$a/2.0.4/$a-2.0.4 $a; done
api=$t/cldcapi11.jar:$t/midpapi20.jar
for name in Guess Counter; do
 mkdir -p "$t/$name/META-INF"
 java -jar "$t/ecj.jar" -1.3 -target 1.1 -bootclasspath "$api" -d "$t/$name" sources/$name.java
 cat > "$t/$name/META-INF/MANIFEST.MF" <<END
Manifest-Version: 1.0
MIDlet-Name: $name
MIDlet-Version: 1.0.0
MIDlet-Vendor: GPRS club
MIDlet-1: $name, , $name
MicroEdition-Profile: MIDP-2.0
MicroEdition-Configuration: CLDC-1.1

END
 java -jar "$t/proguard.jar" -injars "$t/$name" -outjars "$t/$name.jar" -libraryjars "$api" -microedition -dontshrink -dontoptimize -dontobfuscate
 cp "$t/$name.jar" seed/
done
