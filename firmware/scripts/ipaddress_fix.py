# MideaUART (Frame/FrameData.h) používá IPAddress, ale na ESP8266 ho nikde neinkluduje.
# Vnutí <IPAddress.h> všem C++ souborům včetně knihoven.
Import("env")
env.Append(CXXFLAGS=["-include", "IPAddress.h"])
