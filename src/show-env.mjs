import 'dotenv/config';

console.log('Current effective environment:');
console.log(`OCTO_CDP_URL=${process.env.OCTO_CDP_URL || '[EMPTY]'}`);
console.log(`OCTO_LOCAL_API=${process.env.OCTO_LOCAL_API || 'http://127.0.0.1:58888'}`);
console.log(`OCTO_PROFILE_UUID=${process.env.OCTO_PROFILE_UUID || '[EMPTY]'}`);
console.log(`OCTO_ONLY_LOCAL=${process.env.OCTO_ONLY_LOCAL || 'true'}`);

