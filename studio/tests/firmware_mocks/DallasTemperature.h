#pragma once
class OneWire;class DallasTemperature {public: explicit DallasTemperature(OneWire*);void begin();unsigned char getDS18Count();void setWaitForConversion(bool);void setResolution(int);void requestTemperatures();float getTempCByIndex(int);};
