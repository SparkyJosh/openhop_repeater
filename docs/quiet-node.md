# Be a quiet node: keeping a LoRa mesh usable

A MeshCore mesh shares one radio channel. Every packet one node sends is repeated by many repeaters, and while one
radio is transmitting, everyone else nearby has to wait. This page is about the traffic that nobody reads:
bots, automatic status checks and test messages. It's for bot writers, people who monitor their nodes, and
repeater owners.

None of this needs new firmware. It's all settings and habits you can change today.

## What we measured

One listen-only receiver at a house in a large, flat valley, logging every packet it heard for 62 hours
(Dec 24-26, 2026):

- The channel was **busy 9% of the time** at the house (about 5.5 minutes of every hour).
- **72% of that airtime was repeat copies** of packets already heard once. The average packet was heard 3.6 times.
- **63% of the airtime was copies that had already travelled 8 or more hops.** More than a third had travelled 12+.
- **Channel messages were 49% of airtime. One test channel alone was 12.7%**, the biggest single source.
  Adverts were 14%.
- Some automatic requests repeated like clockwork. One pair of nodes exchanged a request about every 5 minutes,
  all day. Others ran about 80 times a day each. One node sent about 20 flood adverts a day, where 1-3 is normal.
- **0% of the traffic used region scopes.** Regions only help once people set them up, and here nobody has.

So one packet from a bot turns into dozens of transmissions across the valley, and most of the channel is
spent on copies that have travelled a long way.

## If you run a bot or monitor your nodes

**Use the internet when you have it.** If your bot or monitoring box has Wi-Fi or a network cable, send
health, battery, temperature and status reports over MQTT, a web API or your own dashboard, not over the mesh.
The mesh is for when there's no other way to reach a node.

If it has to go over the mesh:

- **Poll slowly.** Once every 30-60 minutes is plenty for a battery or uptime check. Every few minutes,
  around the clock, is a big share of a busy channel.
- **Use a direct path, not a flood.** After the first reply, MeshCore knows a route to the node, and later
  requests can go straight there instead of flooding the whole mesh. A request that floods every time
  usually means the path keeps getting reset or was never saved.
- **Back off when there's no answer.** If a node doesn't reply, wait longer before trying again (double the
  wait each time) instead of retrying on a fixed timer. A node that's down doesn't need 300 floods a day.
- **Only poll nodes you own** (or have been asked to monitor).
- **Don't run automatic ping, trace or advert loops** to "keep the map fresh". Each one floods.

## If you run a reply bot (test, ping, weather, etc.)

- **Answer only when asked**, on the channel meant for it, with one short reply.
- **Don't reply to every message on a busy channel.** A reply to a test message floods just as far as the test.
- **Rate-limit per user** (for example, one reply per person per few minutes). That stops two bots, or a bot and
  a stuck app, from talking to each other all night.
- **Keep replies short.** Airtime grows with length, and every repeater pays it again.

## If you own a repeater

- **Hop limit (`flood.max`).** In stock MeshCore the default is 64, which is effectively no limit. A packet that has
  already travelled that many hops is mostly reaching areas that heard it from somewhere else. A lower limit
  stops your repeater relaying the far-travelled copies:

  ```
  get flood.max
  set flood.max 16
  ```

  Pick a number that still covers your own area. (16 is only an example; we haven't tested a value on our own
  repeater yet. It's next on our list, and we'll add the results here.) `flood.max.advert` already defaults to 8
  hops for adverts: leave it there.
- **Advert interval.** `flood.advert.interval` defaults to 47 hours. Don't lower it. Your neighbours learn about
  you from the regular 0-hop adverts anyway.
- **Don't block nodes by name or short ID.** Names aren't proof of who someone is. Most packets carry only a
  1-byte sender ID, so a block can hit other people who happen to share it. Talk to the owner first: most
  people running a noisy bot don't know it's noisy.

## Run a cheap observer: are you the noise?

The best way to know what your own node is putting on the air is to listen to it from somewhere else.

- A **$20-30 ESP32 LoRa board** running MQTT observer firmware (for example the observer build of MeshCore at
  github.com/agessaman/MeshCore, `observer-firmware` branch) listens with **repeat off** and uploads every packet it
  hears to an MQTT broker over Wi-Fi: your own server, or a community map.
- From that log you can see how often your node's packets show up, how many copies of each go around, and how much
  airtime per hour your bot or status checks cost.
- It doesn't transmit, so it adds nothing to the noise.

Our own observers are how we found that a test channel, a few clockwork requests and far-travelled repeat copies
were most of our channel. Before that it just felt "busy".

## What we do ourselves

We run a chatbot and a few sensors on the same mesh, so we checked ourselves too:

- **Sensor polling:** once an hour, by direct path. If there's no known route, it floods at most one try every
  6 hours. (It used to poll every 15 minutes; we slowed it down after measuring.)
- **Automatic sensor survey:** turned off.
- **Location tracking:** only when a user asks for it, and by direct path once a route is known.
- **The chatbot only replies when someone talks to it**, on its own channel. Channel messages always flood (they
  have no direct path), so every question and every reply goes across the whole mesh. On a busy test day, with us
  sending most of the questions, the bot's channel was about 1-2% of all channel messages, and close to zero on
  normal days. When we test our own radios, we do it on a quiet channel and keep it short.
- **Our repeater** is running the flood-suppression test linked below, and we plan to try a lower hop limit next.

## More from this repo

- [flood-suppression.md](flood-suppression.md): a field test of a repeater that skips its own relay when enough
  strong neighbours have already relayed the same packet, with results from a nearby receiver: what was saved and
  what it cost.
