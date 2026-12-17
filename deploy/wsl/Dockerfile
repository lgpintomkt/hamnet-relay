FROM hamnet-cuttlefish:local
USER root
ARG ANDROID_BUILD=aosp-android-latest-release/aosp_cf_x86_64_only_phone-userdebug
# No legacy host files or operator data enter this build.
RUN mkdir /relay-base && cvd fetch --default_build="$ANDROID_BUILD" --target_directory=/relay-base \
    && test -x /relay-base/bin/adb && test -s /relay-base/super.img \
    && test -s /relay-base/userdata.img && test -x /root/run_services.sh
COPY boot.sh /usr/local/bin/relay-boot
LABEL org.hamnet-relay.wsl="1"
ENTRYPOINT ["/bin/bash","/usr/local/bin/relay-boot"]
