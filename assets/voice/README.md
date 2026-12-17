Put reference.wav (or reference.mp3 / .m4a) here: 30 s to 3 min of your clean speech. Keep the repo private.

The repository is public, so only encrypted copies (`*.enc`, AES-256) are committed. The workflow decrypts them with the `NF_VOICE_KEY` secret at run time. To replace the voice: encrypt the new file with the same key (`openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -in reference.wav -out reference.wav.enc -pass env:NF_VOICE_KEY`).
