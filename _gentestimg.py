import base64, struct, zlib
c=lambda t,d:struct.pack('>I',len(d))+t+d+struct.pack('>I',zlib.crc32(t+d)&0xffffffff)
ihdr=struct.pack('>IIBBBBB',1,1,8,2,0,0,0)
idat=zlib.compress(b'\x00'+bytes([255,0,0]))
png=b'\x89PNG\r\n\x1a\n'+c(b'IHDR',ihdr)+c(b'IDAT',idat)+c(b'IEND',b'')
b64=base64.b64encode(png).decode()
with open('testimg.b64','w')as f:f.write('data:image/png;base64,'+b64)
