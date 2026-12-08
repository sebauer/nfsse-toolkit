"""Decoder for EA's 'BTree' compression (type 0x46fb): byte-pair substitution with an escape byte.
Layout: 46 FB, u24 BE unpacked size, clue byte, node count n, n x (code, left, right), then the data stream.
A data byte equal to clue is followed by one literal byte; a node code expands to left then right (recursively,
children may only be nodes defined earlier in the table); any other byte is itself."""
def decode(b):
    assert b[0]==0x46 and b[1]==0xfb, b[:2].hex()
    size=(b[2]<<16)|(b[3]<<8)|b[4]
    clue=b[5]; n=b[6]; p=7
    node={}
    for k in range(n):
        node[b[p]]=(b[p+1],b[p+2],k); p+=3
    out=bytearray()
    while len(out)<size and p<len(b):
        c=b[p]; p+=1
        if c==clue: out.append(b[p]); p+=1; continue
        st=[(c,n)]
        while st:
            c,lim=st.pop()
            t=node.get(c)
            if t and t[2]<lim: st.append((t[1],t[2])); st.append((t[0],t[2]))
            else: out.append(c)
    assert len(out)==size, (len(out),size)
    return bytes(out)
