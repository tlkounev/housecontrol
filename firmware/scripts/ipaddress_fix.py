# MideaUART (Frame/FrameData.h) uses IPAddress but includes it nowhere on the ESP8266.
# Forces <IPAddress.h> into all C++ files including the libraries.
Import("env")
env.Append(CXXFLAGS=["-include", "IPAddress.h"])
