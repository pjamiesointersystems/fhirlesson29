### WHen using Redis need to start it up with Docker
docker run -p 6379:6379 --name redis -d redis:7
### to access the redis container and inspect the keys
docker exec -it redis bash
### once inside the container, start the redis cli
redis-cli
### verify redis is running by typing `ping` you should see `pong`
### get all the keys
KEYS facade3:*
### to see what a particular key is storing
GET <that-key>
