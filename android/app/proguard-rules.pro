# a crash in a log someone shares has to be readable, and the source is public anyway
-dontobfuscate
-keepattributes SourceFile,LineNumberTable

# python calls this one by its name
-keep interface com.sunnypatel.sunnify.EngineListener { *; }
