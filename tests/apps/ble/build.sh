set -euo pipefail
# The same made-up advertisement sent from Java, Kotlin and C++, each in its own APK. Usage: build.sh OUTDIR
out=$1; bt=$(ls -d $ANDROID_HOME/build-tools/* | sort -V | tail -1); jar=$(ls -d $ANDROID_HOME/platforms/android-*/android.jar | sort -V | tail -1)
ndk=$(ls -d $ANDROID_HOME/ndk/* | sort -V | tail -1)/toolchains/llvm/prebuilt/linux-x86_64/bin
w=$(mktemp -d); cd $w
echo '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.example.ble"><application android:label="Ble"/></manifest>' > AndroidManifest.xml
pack() { $bt/aapt2 link -o $out/$1.apk -I $jar --manifest AndroidManifest.xml --min-sdk-version 26 --target-sdk-version 34; $bt/d8 --release --min-api 26 --lib $jar --output . $(find $1 -name '*.class'); zip -q $out/$1.apk classes.dex; }
cat > J.java <<'J'
import android.bluetooth.le.*;
public class J { void go(BluetoothLeAdvertiser a, AdvertiseCallback c) {
 a.startAdvertising(new AdvertiseSettings.Builder().build(), new AdvertiseData.Builder().addManufacturerData(0xFFFF, new byte[]{1,2}).build(), c); } }
J
mkdir java; javac -source 8 -target 8 -cp $jar -d java J.java 2>/dev/null; pack java
cat > K.kt <<'K'
import android.bluetooth.le.*
import android.os.ParcelUuid
class K { fun go(a: BluetoothLeAdvertiser, c: AdvertisingSetCallback, u: ParcelUuid) {
  val d = AdvertiseData.Builder().addServiceUuid(u).build()
  a.startAdvertisingSet(AdvertisingSetParameters.Builder().build(), d, null, null, null, c) } }
K
mkdir kotlin; kotlinc -cp $jar K.kt -d kotlin 2>/dev/null; pack kotlin
cat > c.cpp <<'C'
#include <jni.h>
extern "C" JNIEXPORT void Java_N_go(JNIEnv* e, jobject, jobject adv, jobject b, jbyteArray d, jobject u) {
 jclass k = e->FindClass("android/bluetooth/le/AdvertiseData$Builder");
 e->CallObjectMethod(b, e->GetMethodID(k, "addServiceData", "(Landroid/os/ParcelUuid;[B)Landroid/bluetooth/le/AdvertiseData$Builder;"), u, d);
 jclass a = e->FindClass("android/bluetooth/le/BluetoothLeAdvertiser");
 e->CallVoidMethod(adv, e->GetMethodID(a, "startAdvertising", "(Landroid/bluetooth/le/AdvertiseSettings;Landroid/bluetooth/le/AdvertiseData;Landroid/bluetooth/le/AdvertiseCallback;)V"), nullptr, nullptr, nullptr); }
C
echo 'public class N { static { System.loadLibrary("n"); } native void go(Object a, Object b, byte[] d, Object u); }' > N.java
mkdir cpp; javac -source 8 -target 8 -d cpp N.java 2>/dev/null; pack cpp
mkdir -p lib/arm64-v8a; $ndk/aarch64-linux-android26-clang++ -shared -fPIC -O2 -s c.cpp -o lib/arm64-v8a/libn.so; zip -qr $out/cpp.apk lib
