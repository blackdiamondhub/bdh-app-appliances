#!/bin/sh
# The app-ci.yml@v0 "hub" job, locally: this app's wheel next to a hub checkout, Django checks, hub_smoke
# and the app tests under the hub's settings. Run it in python:3.12 with the app at /w/app and a fresh
# hub checkout at /w/hub (it edits the checkout the way app-ci does):
#
#   git clone -q --depth 1 https://github.com/blackdiamondhub/BlackDiamondHub hub
#   docker run --rm -v "$PWD/app:/w/app" -v "$PWD/hub:/w/hub" python:3.12 sh /w/app/tools/hub_ci.sh
#
# Prints HUB_SMOKE_OK and HUB_TESTS_OK on success; exits non-zero on the first failure.
set -e
APP_ID=home_appliances
export DJANGO_SETTINGS_MODULE=BlackDiamondHub.settings_test DJANGO_SECRET_KEY=ci HUB_SITE=ci
cd /w/hub
rm -rf "$APP_ID"
sed -i "/['\"]${APP_ID}\.plugin\.spec['\"]/d" BlackDiamondHub/settings.py
default=$(python3 -c "import re;print(re.search(r'DEFAULT_SITE = \"(\w+)\"', open('hub/site.py').read())[1])")
rm -rf sites/ci
cp -r "sites/$default" sites/ci
sed -i '/^[[:space:]]*runtime[[:space:]]*=/d' sites/ci/site.toml
apt-get -qq update >/dev/null 2>&1 && apt-get -qq install -y libzbar0 libpq-dev >/dev/null 2>&1
pip -q install --root-user-action=ignore --upgrade pip build
pip -q install --root-user-action=ignore -r requirements.txt
[ -n "$BDH_SDK_SPEC" ] && pip -q install --root-user-action=ignore "$BDH_SDK_SPEC"
python -m bdh_sdk.lint /w/app
rm -rf /tmp/dist
python -m build -q --wheel -o /tmp/dist /w/app >/dev/null 2>&1
pip -q install --root-user-action=ignore /tmp/dist/*.whl
python manage.py check
python manage.py collectstatic --noinput >/dev/null
python manage.py hub_smoke --app "$APP_ID"
echo HUB_SMOKE_OK
python manage.py test "$APP_ID" --settings=BlackDiamondHub.settings_test --exclude-tag=selenium -v 1
echo HUB_TESTS_OK
